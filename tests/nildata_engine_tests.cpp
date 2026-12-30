#include "nildata.hpp"

#include <functional>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
int checks = 0;
int failures = 0;

void expect(bool condition, const std::string &name) {
  ++checks;
  if (!condition) { ++failures; std::cerr << "FAIL: " << name << '\n'; }
}

void rejects(const std::function<void()> &action, const std::string &name) {
  try { action(); expect(false, name); }
  catch (const std::exception &) { expect(true, name); }
}

std::string succeeds(const std::string &operation, const std::string &source = {},
                     const std::string &argument = {}, std::int64_t index = 0) {
  const auto result = nil::data::request(operation, source, argument, index);
  expect(result.size() == 2 && result[0].empty() && result[1].find('\0') == std::string::npos,
         "request success: " + operation + (result.size() == 2 ? " " + result[0] : " invalid response"));
  return result.size() == 2 ? result[1] : "";
}

void fails(const std::string &operation, const std::string &source = {},
           const std::string &argument = {}, std::int64_t index = 0) {
  const auto result = nil::data::request(operation, source, argument, index);
  expect(result.size() == 2 && !result[0].empty() && result[1].empty() &&
         result[0].find('\0') == std::string::npos, "request rejection: " + operation);
}

std::string nested(unsigned depth) {
  return std::string(depth, '[') + "null" + std::string(depth, ']');
}

std::string wide(std::size_t values) {
  std::string result = "[";
  for (std::size_t i = 0; i < values; ++i) { if (i) result += ','; result += "null"; }
  return result + ']';
}

void bounded_json_values() {
  const std::string large = "[\"" + std::string(nil::data::max_bytes + 17, 'x') + "\"]";
  const std::string config = "bounded_json:2097152:";
  expect(succeeds(config + "from_json", large) == large, "explicit JSON Value budget accepts a large input");
  fails("from_json", large);
  fails("bounded_json:1048576:from_json", large);
  expect(succeeds("bounded_json:67108864:from_json", "[]") == "[]", "opt-in parse accepts 64 MiB byte budgets");
  fails("bounded_json:0:from_json", "[]");
  fails("bounded_json:-1:from_json", "[]");
  fails("bounded_json:2097152:dump", "[]");
  const auto object = succeeds(config + "set", "{}", "[\"payload\"," + large + "]");
  expect(succeeds(config + "get", object, "payload") == large, "bounded JSON member keeps exact value");
  expect(succeeds(config + "optional_get", object, "payload") == large &&
         succeeds(config + "optional_get", object, "absent").empty(), "bounded optional member preserves presence");
  const auto batch = succeeds(config + "set_fields", object, R"({"nullable":null,"revision":2})");
  expect(succeeds(config + "optional_get", batch, "nullable") == "null" &&
         succeeds(config + "optional_get", batch, "revision") == "2" &&
         succeeds(config + "optional_get", batch, "payload") == large,
         "bounded field updates preserve unrelated data and keep explicit null");
  expect(succeeds(config + "set_fields", batch, R"({"payload":[],"revision":3})") ==
         R"({"nullable":null,"payload":[],"revision":3})", "bounded updates replace fields together");
  fails(config + "set_fields", object, "[]");
  fails(config + "set_fields", object, R"({"dup":1,"dup":2})");
  fails(config + "set_fields", object, std::string("{\"second\":") + large + "}");
  const auto items = nil::data::request(config + "array_items", large, "", 1);
  expect(items == std::vector<std::string>{"", "1", large.substr(1, large.size() - 2)}, "bounded array returns its exact prefix");
  expect(succeeds(config + "to_json", object) == object, "bounded serialization preserves the object");
  expect(succeeds(config + "has", object, "payload") == "true", "bounded membership can inspect a large object");
  expect(succeeds(config + "size", object) == "1", "bounded size operates on a large object");
  expect(succeeds(config + "erase_key", object, "payload") == "{}" &&
         succeeds(config + "erase_key", object, "missing") == object, "bounded erase only removes the requested field");
  const auto decoded = large.substr(2, large.size() - 4);
  const auto encoded = succeeds(config + "string", "", decoded);
  expect(succeeds(config + "text", encoded) == decoded, "bounded text round trips a large Unicode-safe value");
  expect(succeeds(config + "optional_at", large, "", 0) == encoded, "bounded array access preserves a large item");
  expect(succeeds(config + "replace", large, "5", 0) == "[5]", "bounded array replacement preserves its index");
  fails(config + "string", "", std::string(nil::data::max_bytes, '\t'));
  expect(succeeds(config + "optional_at", large, "", 1).empty(), "bounded array access reports an absent item");
  fails(config + "optional_at", large, "", -1);
  const std::string encoded_controls = R"({"a":[null,true,false,9007199254740993,"\u0000\u000a","é"],"b\"":{}})";
  expect(succeeds("bounded_json:" + std::to_string(encoded_controls.size()) + ":to_json",
                  encoded_controls) == encoded_controls, "exact reservation counts values, UTF-8, escaping and punctuation");
  fails("bounded_json:" + std::to_string(encoded_controls.size() - 1) + ":from_json",
        R"({"a":[null,true,false,9007199254740993,"\u0000\n","é"],"b\"":{}})");
  fails(config + "replace", large, "5", 1);
  fails("size", object);
  fails("text", encoded);
  fails(config + "append", large, large);
  const std::size_t previous_byte_ceiling = 32 * nil::data::max_bytes;
  const std::string larger_input = "[" + std::string(previous_byte_ceiling - 1, ' ') + "0]";
  expect(succeeds("bounded_json:67108864:from_json", larger_input) == "[0]",
         "expanded JSON budgets accept valid input over 32 MiB");
  fails("bounded_json:33554432:from_json", larger_input);
}

void bounded_array_object_find() {
  const std::string action = ":array_find_object_by_text_fields";
  const std::string budget = "bounded_json:1024" + action;
  const std::string source = R"([null,{"id":42,"group":"blue"},{"id":"42"},{"id":"42","group":"Blue"},{"id":"42","group":"blue","order":1.02e+3},{"id":"42","group":"blue","order":2}])";
  const std::string selectors = R"({"group":"blue","id":"42"})";
  expect(succeeds(budget, source, selectors, 6) == R"({"group":"blue","id":"42","order":1.02e+3})",
         "text lookup skips invalid candidates, requires all selectors and preserves the first matched object");
  expect(succeeds(budget, source, R"({"id":"4242"})", 6).empty(), "substring does not match");
  expect(succeeds(budget, "[]", selectors, 0).empty(), "zero items permits an empty array");
  expect(succeeds(budget, R"([{"":"", "h\u0000":"\u00e9\u0000"}])",
                  R"({"h\u0000":"é\u0000","":""})", 1) == R"({"":"","h\u0000":"é\u0000"})",
         "text selectors compare decoded UTF-8 and preserve escaped NUL in keys and values");
  fails(budget, source, selectors, -1);
  fails(budget, source, selectors, 5);
  fails(budget, R"([{"id":"42","group":"blue"},null])", selectors, 1);
  fails(budget, R"([{"id":"42","group":"blue"}, {"a":0,"a":1}])", selectors, 2);
  fails(budget, R"([{"id":"42","group":"blue"},])", selectors, 2);
  fails(budget, R"({"id":"42","group":"blue"})", selectors, 1);
  for (const char *invalid : {"{}", "[]", R"({"id":42})", R"({"id":null})", R"({"id":"42","id":"43"})", R"({"id":)"})
    fails(budget, source, invalid, 6);

  const std::string compact = R"([{"key":"x"}])";
  const auto exact = "bounded_json:" + std::to_string(compact.size()) + action;
  expect(succeeds(exact, compact, R"({"key":"x"})", 1) == R"({"key":"x"})",
         "byte limit includes the entire source and accepts equality");
  fails(exact, compact + " ", R"({"key":"x"})", 1);
  fails(exact, "[]", R"({"key":"oversized"})", 0);
  fails("bounded_json:0" + action, "[]", R"({"key":"x"})", 0);
  fails("bounded_json:100663297" + action, "[]", R"({"key":"x"})", 0);
  const std::string escapes = R"([{"key":"x","value":"\t\t\t"}])";
  fails("bounded_json:" + std::to_string(escapes.size()) + action, escapes, R"({"key":"x"})", 1);
}

void bounded_json_96_mib() {
  const std::string budget = "bounded_json:100663296:";
  fails("bounded_json:100663297:from_json", "[]");
  fails(budget + "dump", "[]");
  {
    const auto maximum = 96 * nil::data::max_bytes;
    std::string source(maximum + 1, ' ');
    source.front() = '[';
    source[maximum - 2] = '0';
    source[maximum - 1] = ']';
    fails(budget + "from_json", source);
    source.pop_back();
    expect(succeeds(budget + "from_json", source) == "[0]", "opt-in parse accepts exactly 96 MiB");
    fails("bounded_json:67108864:from_json", source);
  }
  {
    const auto tabs = 12 * nil::data::max_bytes;
    std::string source = "[\"";
    source.reserve(2 * tabs + 4);
    for (std::size_t i = 0; i < tabs; ++i) source += "\\t";
    source += "\"]";
    const auto result = nil::data::request(budget + "from_json", source, "", 0);
    expect(result.size() == 2 && result[0].empty() && result[1].size() == 6 * tabs + 4 &&
           result[1].compare(0, 8, "[\"\\u0009") == 0, "canonical JSON output can exceed 64 MiB");
    fails("bounded_json:67108864:from_json", source);
    fails("bounded_json:67108864:array_items", source, "", 1);
    const auto items = nil::data::request(budget + "array_items", source, "", 1);
    expect(items.size() == 3 && items[0].empty() && items[1] == "1" &&
           items[2].size() == 6 * tabs + 2 && items[2].compare(0, 7, "\"\\u0009") == 0,
           "array items preserve their encoding above 64 MiB");
  }
  expect(succeeds(budget + "from_json", nested(32)) == nested(32), "96 MiB budget accepts 32 nesting levels");
  fails(budget + "from_json", nested(33));
  const auto node_ceiling = 32 * nil::data::max_nodes;
  expect(succeeds(budget + "size", wide(node_ceiling - 1)) == std::to_string(node_ceiling - 1),
         "96 MiB budget retains the 2097152-value ceiling");
  fails(budget + "from_json", wide(node_ceiling));
}

void object_fields() {
  const auto extract = [](const std::string &source, const std::string &limit, std::int64_t count) {
    return nil::data::request("json_object_fields", source, limit, count);
  };
  const std::vector<std::string> expected{"", "z", "string", "a\nb", "a", "number", "1.020e+5",
      "nested", "object", R"({ "k" : [true, null] })", "", "string", ""};
  expect(extract(R"({"z":"a\nb","a":1.020e+5,"nested":{ "k" : [true, null] },"":""})", "65536", 4)
         == expected, "JSON fields retain source order, exact JSON spelling and decoded strings");
  expect(extract("{}", "2", 0) == std::vector<std::string>{""}, "An empty JSON object meets its exact limits");
  const auto text = std::string(nil::data::max_bytes + 7, 'x');
  const auto big = "{\"payload\":\"" + text + "\"}";
  expect(extract(big, std::to_string(big.size()), 1) == std::vector<std::string>{"", "payload", "string", text},
         "Explicit bounded extraction can read a field larger than a standard NILData Value");
  fails("from_json", big);
  fails("json_object_fields", big, std::to_string(big.size() - 1), 1);
  fails("json_object_fields", "{\"a\":1}", "100", 0);
  expect(extract("{}", "201326592", 0) == std::vector<std::string>{""},
         "bounded object fields accept an explicit 192 MiB ceiling");
  fails("json_object_fields", "{}", "201326593", 0);
  fails("json_object_fields", "{}", "010X", 0);
  fails("json_object_fields", "{}", "80", 4097);
  std::string many_fields = "{";
  for (int i = 0; i < 4096; ++i) {
    if (i != 0) many_fields += ',';
    many_fields += "\"field-" + std::to_string(i) + "\":{\"value\":" + std::to_string(i) + "}";
  }
  many_fields += '}';
  const auto all_fields = extract(many_fields, std::to_string(many_fields.size()), 4096);
  expect(all_fields.size() == 1 + 4096 * 3 && all_fields[1] == "field-0" &&
         all_fields[1 + 2047 * 3] == "field-2047" &&
         all_fields[1 + 4095 * 3] == "field-4095" && all_fields.back() == R"({"value":4095})",
         "bounded extraction enumerates a wide object with field data in source order");
  fails("json_object_fields", many_fields, std::to_string(many_fields.size()), 4095);
  fails("json_object_fields", "{}", "80", -1);
  fails("json_object_fields", "{\"p\":\"\\u0000\"}", "80", 1);
  fails("json_object_fields", "{\"p\":\"\xff\"}", "80", 1);
  fails("json_object_fields", "{\"a\":" + nested(33) + "}", "65536", 1);
  fails("json_object_fields", "{\"a\":" + wide(nil::data::max_nodes) + "}", "1048576", 1);
  const auto malformed = extract(R"({"private":"secret", "private":5})", "200", 2);
  expect(malformed.size() == 2 && malformed[0] == "invalid JSON object" && malformed[1].empty(),
         "Malformed JSON exposes no fields and does not echo their names or contents");
}

void yaml() {
#ifdef NIL_ENABLE_LIBYAML
  const std::string source = "---\n"
      "config:\n  states: [Todo, 'In Progress', Done]\n  verified: TRUE\n  missing: ~\n"
      "  threshold: +.25\n  weights: [0x10, 0o20, -0, 005, 1.e+2, !!float 2, !!str 42]\n"
      "  literal: |\n    first\n    second\n  folded: >-\n    one\n    two\n"
      "  names: [., -.e2, '+-1', 2026-12-03, café]\n";
  const auto decoded = succeeds("from_yaml", source);
  expect(decoded == R"({"config":{"folded":"one two","literal":"first\u000asecond\u000a","missing":null,"names":[".","-.e2","+-1","2026-12-03","café"],"states":["Todo","In Progress","Done"],"threshold":0.25,"verified":true,"weights":[16,16,-0,5,1.0e+2,2.0,"42"]}})",
         "nested YAML data and portable scalar conversions: " + decoded);
  expect(succeeds("from_yaml", "# comment only\n") == "null", "empty YAML document");
  expect(succeeds("from_yaml", "a: Ｎ\r\nfalse: true\r\n") == R"({"a":"Ｎ","false":true})", "UTF-8 text and string keys");
  expect(succeeds("from_yaml", nested(32)) == nested(32), "YAML depth boundary");
  for (const auto &bad : {std::string("x: 1\n\"x\": 2\n"), std::string("? [foo, bar]\n: value\n"),
       std::string("one: &anchor [1]\ntwo: *anchor\n"), std::string("value: !custom private\n"),
       std::string("---\none\n---\ntwo\n"), std::string("\xff"), nested(33), wide(nil::data::max_nodes),
       std::string(nil::data::max_bytes + 1, ' '), std::string("a: ')\n")}) fails("from_yaml", bad);
  const auto malformed = nil::data::request("from_yaml", "marker-private: [unterminated\n", "", 0);
  expect(malformed[0].find("YAML line") != std::string::npos && malformed[0].find("marker-private") == std::string::npos,
         "YAML errors give position and omit source text");
#else
  const auto unavailable = nil::data::request("from_yaml", "a: true", "", 0);
  expect(unavailable.size() == 2 && unavailable[0].find("unavailable") != std::string::npos && unavailable[1].empty(),
         "YAML reports unavailable without libyaml");
#endif
}

void conversions() {
  const std::string document =
      "# A data document, not executable Matrix.\n"
      "nildata 1 # version\n"
      "object\n"
      "  enabled is true\n"
      "  missing is null\n"
      "  workers is 99999999999999999999999999999999999999999\n"
      "  scale is -1.60e+9999\n"
      "  name is \"  # end object \\\" \\n\\t\\u0000\" # comment\n"
      "  \"\" is an array\n"
      "    item is an object\n"
      "      end is false\n"
      "    end object\n"
      "    item is -0\n"
      "  end array\n"
      "end object\n";
  const auto json = nil::data::to_json(document);
  const auto normalized = nil::data::normalize(document);
  expect(normalized.find("nildata 1\nobject\n") == 0, "canonical root spelling");
  expect(normalized.find("# comment") == std::string::npos, "comments omitted");
  expect(normalized.find("end is false") != std::string::npos, "keyword member remains valid");
  expect(nil::data::to_json(normalized) == json, "NILData normalization preserves values");
  expect(nil::data::from_json(json) == normalized, "JSON shares deterministic writer");
  expect(nil::data::normalize(normalized) == normalized, "normalization idempotent");
  expect(json.find("-1.60e+9999") != std::string::npos, "decimal lexeme not converted to float");
  expect(json.find("99999999999999999999999999999999999999999") != std::string::npos,
         "integer lexeme not narrowed");
  expect(json.find("\\u0000") != std::string::npos && json.find('\0') == std::string::npos,
         "escaped NUL preserved as JSON");
  expect(nil::data::to_json("nildata 1\r\nan array\r\nitem is 1\r\nend array\r\n") == "[1]",
         "root article and CRLF");
  expect(nil::data::to_json("nildata 1\nobject\n\"quote\\\"#key\" is \"#value\" # comment\nend object") ==
         "{\"quote\\\"#key\":\"#value\"}", "comment detection respects escaped quotes");
  expect(nil::data::from_json("{\"z\":1,\"a\":2}") ==
         "nildata 1\nobject\n  a is 2\n  z is 1\nend object\n", "sorted keys");
  for (const auto &source : std::vector<std::string>{"null", "true", "false", "0", "-0", "1.00", "1E-2",
           "\"\"", "\"  leading and trailing  \"", "\"\\ud83d\\ude80\"", "{}", "[]",
           "{\"line\\nkey\":[\"end object\",{},[],false]}", "\"caf\xc3\xa9\""}) {
    const auto data = nil::data::from_json(source);
    expect(nil::data::to_json(data) == succeeds("to_json", source), "JSON value round trip");
  }
}

void malformed() {
  for (const auto &source : std::vector<std::string>{
      "", "object\nend object\n", "nildata 2\nnull\n", "nildata 1\n",
      "nildata 1\nnull\nfalse\n", "nildata 1\nobject\n", "nildata 1\narray\nend object\n",
      "nildata 1\nobject\na is 1\na is 2\nend object\n",
      "nildata 1\nobject\na is 1\n\"\\u0061\" is 2\nend object\n",
      "nildata 1\nobject\nbad-name is 1\nend object\n",
      "nildata 1\nobject\n\"name\"is 1\nend object\n",
      "nildata 1\nobject\na becomes 1\nend object\n",
      "nildata 1\narray\nname is 1\nend array\n",
      "nildata 1\narray\n\"item\" is 1\nend array\n",
      "nildata 1\nobject\na is object\nend object\nend object\n",
      "nildata 1\n[]\n", "nildata 1\n{}\n", "nildata 1\nlist\nend list\n",
      "nildata 1\n\"unterminated\n", "nildata 1\n\"bad\\q\"\n",
      "nildata 1\n\"\\ud800\"\n", "nildata 1\n\"\\udc00\"\n",
      "nildata 1\n01\n", "nildata 1\n+1\n", "nildata 1\n-.5\n",
      "nildata 1\n1.\n", "nildata 1\n1e\n", "nildata 1\nNaN\n",
      "nildata 1\nnegative 1.6\n", "nildata 1\ntrue false\n"}) {
    rejects([&] { (void)nil::data::to_json(source); }, "invalid NILData rejected");
    fails("load", source);
  }
  for (const auto &source : std::vector<std::string>{"", "{", "[1,]", "{\"x\":1,\"x\":2}",
      "{\"a\":1,\"\\u0061\":2}", "{\"x\":}", "\"\\u000x\"", "01", "true false", "1e+", "--1"}) {
    rejects([&] { (void)nil::data::from_json(source); }, "invalid JSON rejected");
    fails("from_json", source);
  }
  const std::string bad_utf8("\xc0\xaf", 2);
  fails("string", "", bad_utf8);
  fails("load", "nildata 1\nnull\n# " + bad_utf8);
  fails("from_json", "\"" + bad_utf8 + "\"");
  for (const auto &operation : {"kind", "text", "number", "boolean", "size", "get", "has", "at",
                                "key", "set", "append", "replace", "erase_key", "erase_at", "dump", "to_json"})
    fails(operation, "{invalid public backing", "x");
  fails("string", "", std::string("a\0b", 3));
  fails("has", "{}", std::string("a\0b", 3));
  fails("load", std::string("nildata 1\nnull\n#\0", 18));
  fails("unsupported", "null");
  try { (void)nil::data::to_json("nildata 1\nobject\n  x is 01\nend object\n"); }
  catch (const std::exception &error) { expect(std::string(error.what()).find("line 3") != std::string::npos, "line diagnostics"); }
}

void values() {
  expect(succeeds("null") == "null", "null constructor");
  expect(succeeds("object") == "{}", "object constructor");
  expect(succeeds("array") == "[]", "array constructor");
  expect(succeeds("string", "", "a\nb") == "\"a\\u000ab\"", "string constructor escapes controls");
  expect(succeeds("integer", "", "999999999999999999999999999") == "999999999999999999999999999", "exact integer constructor");
  expect(succeeds("decimal", "", "1e9999") == "1e9999", "exact decimal constructor");
  expect(succeeds("flag", "", "false") == "false", "boolean constructor");
  fails("integer", "", "1.0"); fails("integer", "", "1e2"); fails("integer", "", " 1");
  fails("decimal", "", "1"); fails("decimal", "", "\"1.0\""); fails("flag", "", "1"); fails("flag", "", " true");
  const std::vector<std::pair<std::string, std::string>> kinds = {
      {"null", "null"}, {"true", "boolean"}, {"-1", "integer"}, {"1e0", "decimal"},
      {"\"text\"", "text"}, {"[]", "array"}, {"{}", "object"}};
  for (const auto &entry : kinds) expect(succeeds("kind", entry.first) == entry.second, "kind classification");
  expect(succeeds("text", "\"a\\nb\"") == "a\nb", "decoded text");
  expect(succeeds("text", "\"\"").empty(), "empty text extraction");
  expect(succeeds("number", "-0.00E+12") == "-0.00E+12", "number extraction preserves lexeme");
  expect(succeeds("boolean", "false") == "false", "boolean extraction");
  fails("text", "null"); fails("text", "\"\\u0000\""); fails("number", "\"1\""); fails("boolean", "0");
  expect(succeeds("get", "{\"present\":null}", "present") == "null", "null member is present");
  expect(succeeds("has", "{\"present\":null}", "present") == "true", "has present null");
  expect(succeeds("has", "{\"present\":null}", "absent") == "false", "has absent");
  fails("get", "{}", "absent"); fails("has", "[]", "absent");
  expect(succeeds("key", "{\"\":1,\"z\":2}", "", 0).empty(), "empty key extraction");
  expect(succeeds("key", "{\"z\":1,\"a\":2}", "", 1) == "z", "sorted key traversal");
  fails("key", "{\"\\u0000\":1}"); fails("key", "{}", "", 0); fails("key", "{}", "", -1);
  expect(succeeds("at", "[null,\"b\"]", "", 1) == "\"b\"", "array lookup");
  fails("at", "[]", "", 0); fails("at", "[1]", "", -1); fails("at", "{}", "", 0);
  expect(succeeds("size", "[]") == "0", "empty array size");
  expect(succeeds("size", "{\"a\":null}") == "1", "object size"); fails("size", "null");
  expect(succeeds("set", "{}", "[\"key\",[1,true]]") == "{\"key\":[1,true]}", "object set");
  expect(succeeds("set", "{\"key\":1}", "[\"key\",null]") == "{\"key\":null}", "object replace");
  expect(succeeds("set", "{}", "[\"\\u0000\",\"\\u0000\"]") == "{\"\\u0000\":\"\\u0000\"}", "escaped NUL stays encoded");
  fails("set", "{}", "[]"); fails("set", "{}", "[1,2]"); fails("set", "[]", "[\"a\",1]");
  expect(succeeds("append", "[1]", "{\"a\":false}") == "[1,{\"a\":false}]", "array append");
  expect(succeeds("replace", "[1,2]", "null", 1) == "[1,null]", "array replacement");
  fails("replace", "[]", "null", 0); fails("replace", "[1]", "null", -1);
  expect(succeeds("erase_at", "[1,2,3]", "", 1) == "[1,3]", "array remove preserves order");
  fails("erase_at", "[]"); fails("erase_at", "[1]", "", -1);
  expect(succeeds("erase_key", "{\"a\":1,\"b\":2}", "a") == "{\"b\":2}", "object remove");
  expect(succeeds("erase_key", "{}", "missing") == "{}", "absent object removal");
}

void bulk_arrays() {
  const std::string source = R"([-0.000e+2,{"z":3,"a":2},null,"a\u0000b"])";
  expect(nil::data::request("array_items", source, "", 2) ==
             std::vector<std::string>{"", "4", "-0.000e+2", R"({"a":2,"z":3})"},
         "bulk prefix preserves order, exact numbers and canonical JSON");
  expect(nil::data::request("array_items", source, "", 1000) ==
             std::vector<std::string>{"", "4", "-0.000e+2", R"({"a":2,"z":3})", "null", R"("a\u0000b")"},
         "bulk iteration stops at the end and preserves encoded NUL");
  expect(nil::data::request("array_items", source, "", 0) == std::vector<std::string>{"", "4"},
         "zero item limit returns an empty successful reply");
  expect(nil::data::request("array_items", "[]", "", 1) == std::vector<std::string>{"", "0"},
         "empty array returns an empty successful reply");
  fails("array_items", "{}", "", 0);
  fails("array_items", "[1]", "", -1);
  fails("array_items", "[1,]", "", 1);
  fails("array_items", wide(nil::data::max_nodes), "", 1);
  fails("array_items", "[" + nested(nil::data::max_depth) + "]", "", 0);
  fails("array_items", std::string(nil::data::max_bytes + 1, ' '), "", 1);
  std::string escaped_item = "\"";
  for (std::size_t i = 0; i < nil::data::max_bytes / 8; ++i) escaped_item += "\\t";
  escaped_item += '"';
  const auto escaped = "[" + escaped_item + "," + escaped_item + "]";
  const auto bounded_prefix = nil::data::request("array_items", escaped, "", 1);
  expect(bounded_prefix.size() == 3 && bounded_prefix[0].empty(), "one escaped item fits the output budget");
  fails("array_items", escaped, "", 2);
}

void legacy() {
  const std::string source = "object root\nfield truth\ntrue\nend truth\nlist names\nitem\nhello\nend item\nend names\nend root\n";
  expect(nil::data::to_json(nil::data::import_legacy(source)) == "{\"names\":[\"hello\"],\"truth\":\"true\"}",
         "legacy library keeps scalar text and explicit list");
  expect(succeeds("legacy", source) == "{\"names\":[\"hello\"],\"truth\":\"true\"}", "legacy runtime result is JSON");
  const std::string compiler = "field enabled\ntrue\nend enabled\nobject values\nfield 0\n42\nend 0\nend values\n";
  expect(nil::data::to_json(nil::data::import_legacy(compiler, true)) ==
         "{\"enabled\":\"true\",\"values\":{\"0\":\"42\"}}", "compiler legacy keeps names and ambiguous types");
  expect(succeeds("legacy_compiler", "field name\nx\nend name\n") == "{\"name\":\"x\"}", "single compiler member remains named");
  expect(succeeds("import_legacy_compiler", "") == "{}", "empty compiler object");
  expect(nil::data::to_json(nil::data::import_legacy("field root\nfirst\nsecond\nend root\n")) ==
         "\"first\\u000asecond\"", "legacy multiline text");
  for (const auto &bad : std::vector<std::string>{"", "object root\n", "field root\ntext\n",
       "list root\nitem\ntext\nend root\n", "object root\nunknown\nend root\n",
       "object root\nfield a\nx\nend a\nfield a\ny\nend a\nend root\n",
       "field a\nx\nend a\nfield b\ny\nend b\n"})
    rejects([&] { (void)nil::data::import_legacy(bad); }, "malformed legacy rejected");
  fails("legacy_compiler", "list values\nend values\n");
}

void limits() {
  const auto depth32 = nested(32);
  expect(nil::data::to_json(nil::data::from_json(depth32)) == depth32, "depth 32 boundary");
  fails("from_json", nested(33));
  fails("append", "[]", depth32);
  fails("replace", "[null]", depth32, 0);
  expect(!succeeds("set", "{}", "[\"nested\"," + nested(31) + "]").empty(), "set depth boundary");
  std::string excessive_data = "nildata 1\narray\n";
  for (int i = 0; i < 32; ++i) excessive_data += "item is an array\n";
  excessive_data += "item is null\n";
  for (int i = 0; i < 33; ++i) excessive_data += "end array\n";
  fails("load", excessive_data);
  const auto node_limit = wide(nil::data::max_nodes - 1);
  expect(succeeds("size", node_limit) == "65535", "node limit accepted");
  expect(nil::data::to_json(nil::data::from_json(node_limit)) == node_limit, "node limit round trip");
  fails("from_json", wide(nil::data::max_nodes));
  fails("append", node_limit, "null");
  fails("replace", node_limit, "[null]", 0);
  std::string object = "{";
  for (std::size_t i = 0; i < nil::data::max_nodes - 2; ++i) {
    if (i) object += ',';
    object += '"' + std::to_string(i) + "\":null";
  }
  object += '}';
  fails("set", object, "[\"extra\",[null]]");
  fails("load", std::string(nil::data::max_bytes + 1, ' '));
  fails("from_json", std::string(nil::data::max_bytes + 1, ' '));
  fails("string", "", std::string(nil::data::max_bytes + 1, 'a'));
  fails("string", "", std::string(nil::data::max_bytes / 5, '\t'));
  const auto long_string = '"' + std::string(nil::data::max_bytes - 2, 'a') + '"';
  expect(succeeds("kind", long_string) == "text", "input byte limit accepted");
  fails("dump", long_string);
  fails("append", std::string("[\"") + std::string(nil::data::max_bytes - 4, 'a') + "\"]", "null");
}
} // namespace

int main() {
  try {
    conversions(); malformed(); values(); bulk_arrays(); legacy(); limits(); yaml(); object_fields();
    bounded_json_values(); bounded_array_object_find(); bounded_json_96_mib();
  }
  catch (const std::exception &error) { expect(false, std::string("unexpected exception: ") + error.what()); }
  if (failures) std::cerr << failures << " of " << checks << " checks failed\n";
  else std::cout << checks << " NILData engine checks passed\n";
  return failures ? 1 : 0;
}

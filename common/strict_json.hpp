#pragma once

// Small, strict JSON value parser shared by framework command-line tools.
// It rejects duplicate keys, malformed UTF-8, non-JSON numbers and excessive
// nesting rather than silently normalizing ambiguous configuration.
#include <cctype>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

namespace nil::detail {
struct json {
  enum class kind { null, boolean, number, string, array, object } type = kind::null;
  bool boolean = false;
  std::string text;
  std::vector<json> array;
  std::map<std::string, json> object;
  static json str(std::string value) { json j; j.type = kind::string; j.text = std::move(value); return j; }
  static json flag(bool value) { json j; j.type = kind::boolean; j.boolean = value; return j; }
  static json list() { json j; j.type = kind::array; return j; }
  static json map() { json j; j.type = kind::object; return j; }
  const json &at(const std::string &key) const {
    const auto found = object.find(key);
    if (type != kind::object || found == object.end()) throw std::runtime_error("missing JSON field: " + key);
    return found->second;
  }
};

inline void valid_utf8(const std::string &s) {
  for (std::size_t i = 0; i < s.size();) {
    unsigned char c = s[i++];
    if (c < 0x80) continue;
    unsigned count, value, minimum;
    if (c >= 0xc2 && c <= 0xdf) { count = 1; value = c & 31; minimum = 0x80; }
    else if (c >= 0xe0 && c <= 0xef) { count = 2; value = c & 15; minimum = 0x800; }
    else if (c >= 0xf0 && c <= 0xf4) { count = 3; value = c & 7; minimum = 0x10000; }
    else throw std::runtime_error("JSON requires valid UTF-8");
    while (count--) {
      if (i == s.size() || (static_cast<unsigned char>(s[i]) & 0xc0) != 0x80)
        throw std::runtime_error("JSON requires valid UTF-8");
      value = (value << 6) | (static_cast<unsigned char>(s[i++]) & 63);
    }
    if (value < minimum || value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff))
      throw std::runtime_error("JSON requires valid UTF-8");
  }
}

struct json_object_field {
  std::string name;
  json::kind type;
  std::string contents;
};

class json_parser {
  const std::string &source;
  std::size_t position = 0;
  std::size_t node_limit = 0;
  std::size_t nodes = 0;
  [[noreturn]] void fail(const std::string &message) const {
    throw std::runtime_error(message + " at JSON byte " + std::to_string(position));
  }
  void space() { while (position < source.size() && (source[position] == ' ' || source[position] == '\n' || source[position] == '\r' || source[position] == '\t')) ++position; }
  bool consume(char c) { if (position < source.size() && source[position] == c) { ++position; return true; } return false; }
  unsigned hex4() {
    unsigned n = 0;
    for (int i = 0; i < 4; ++i) {
      if (position == source.size()) fail("incomplete Unicode escape");
      char c = source[position++];
      unsigned digit;
      if (c >= '0' && c <= '9') digit = c - '0';
      else if (c >= 'a' && c <= 'f') digit = c - 'a' + 10;
      else if (c >= 'A' && c <= 'F') digit = c - 'A' + 10;
      else fail("invalid Unicode escape");
      n = n * 16 + digit;
    }
    return n;
  }
  void scalar(std::string &out, unsigned n) {
    if (n < 0x80) out += char(n);
    else if (n < 0x800) { out += char(0xc0 | (n >> 6)); out += char(0x80 | (n & 63)); }
    else if (n < 0x10000) { out += char(0xe0 | (n >> 12)); out += char(0x80 | ((n >> 6) & 63)); out += char(0x80 | (n & 63)); }
    else { out += char(0xf0 | (n >> 18)); out += char(0x80 | ((n >> 12) & 63)); out += char(0x80 | ((n >> 6) & 63)); out += char(0x80 | (n & 63)); }
  }
  std::string string() {
    if (!consume('"')) fail("expected JSON string");
    std::string out;
    while (position < source.size()) {
      const auto start = position;
      while (position < source.size()) {
        const auto c = static_cast<unsigned char>(source[position]);
        if (c < 0x20 || c == '"' || c == '\\') break;
        ++position;
      }
      out.append(source, start, position - start);
      if (position == source.size()) break;
      const auto c = static_cast<unsigned char>(source[position++]);
      if (c == '"') return out;
      if (c < 0x20) fail("unescaped control character");
      if (position == source.size()) fail("incomplete escape");
      switch (source[position++]) {
      case '"': out += '"'; break; case '\\': out += '\\'; break; case '/': out += '/'; break;
      case 'b': out += '\b'; break; case 'f': out += '\f'; break; case 'n': out += '\n'; break;
      case 'r': out += '\r'; break; case 't': out += '\t'; break;
      case 'u': {
        unsigned n = hex4();
        if (n >= 0xd800 && n <= 0xdbff) {
          if (!consume('\\') || !consume('u')) fail("missing low surrogate");
          unsigned low = hex4();
          if (low < 0xdc00 || low > 0xdfff) fail("invalid low surrogate");
          n = 0x10000 + ((n - 0xd800) << 10) + low - 0xdc00;
        } else if (n >= 0xdc00 && n <= 0xdfff) fail("unpaired low surrogate");
        scalar(out, n); break;
      }
      default: fail("invalid string escape");
      }
    }
    fail("unterminated JSON string");
  }
  bool digit() const { return position < source.size() && source[position] >= '0' && source[position] <= '9'; }
  json value(unsigned depth) {
    if (depth > 32) fail("JSON nesting exceeds 32 levels");
    if (node_limit && ++nodes > node_limit) fail("JSON node limit exceeded");
    space();
    if (position == source.size()) fail("expected JSON value");
    if (source[position] == '"') return json::str(string());
    if (consume('{')) {
      auto out = json::map(); space();
      if (consume('}')) return out;
      do {
        space(); auto key = string(); space();
        if (!consume(':')) fail("expected ':'");
        auto item = value(depth + 1);
        if (!out.object.emplace(key, std::move(item)).second) fail("duplicate JSON field: " + key);
        space(); if (consume('}')) return out;
      } while (consume(','));
      fail("expected ',' or '}'");
    }
    if (consume('[')) {
      auto out = json::list(); space();
      if (consume(']')) return out;
      do { out.array.push_back(value(depth + 1)); space(); if (consume(']')) return out; } while (consume(','));
      fail("expected ',' or ']'");
    }
    for (const auto &word : {std::string("true"), std::string("false"), std::string("null")}) {
      if (source.compare(position, word.size(), word) == 0) { position += word.size(); return word == "null" ? json{} : json::flag(word == "true"); }
    }
    auto start = position;
    consume('-');
    if (!consume('0')) { if (!digit()) fail("expected JSON value"); while (digit()) ++position; }
    if (consume('.')) { if (!digit()) fail("missing decimal digits"); while (digit()) ++position; }
    if (consume('e') || consume('E')) { if (!consume('+')) consume('-'); if (!digit()) fail("missing exponent digits"); while (digit()) ++position; }
    json out; out.type = json::kind::number; out.text = source.substr(start, position - start); return out;
  }
public:
  explicit json_parser(const std::string &input, std::size_t maximum_nodes = 0)
      : source(input), node_limit(maximum_nodes) {}
  json parse() { valid_utf8(source); auto out = value(0); space(); if (position != source.size()) fail("unexpected trailing JSON data"); return out; }

  // Keep the raw JSON spelling of compound and scalar values. Only strings
  // need their escapes decoded before handing the field to the caller.
  std::vector<json_object_field> object_fields(std::size_t maximum_fields) {
    valid_utf8(source);
    space();
    if (!consume('{')) fail("expected a JSON object");
    if (node_limit) ++nodes;
    std::vector<json_object_field> fields;
    std::set<std::string> names;
    space();
    if (!consume('}')) {
      do {
        if (fields.size() == maximum_fields) fail("JSON object field limit exceeded");
        space();
        auto name = string();
        if (!names.insert(name).second) fail("duplicate JSON field");
        space();
        if (!consume(':')) fail("expected ':'");
        space();
        const auto start = position;
        auto item = value(1);
        auto contents = item.type == json::kind::string
            ? std::move(item.text) : source.substr(start, position - start);
        fields.push_back({std::move(name), item.type, std::move(contents)});
        space();
        if (consume('}')) break;
        if (!consume(',')) fail("expected ',' or '}'");
      } while (true);
    }
    space();
    if (position != source.size()) fail("unexpected trailing JSON data");
    return fields;
  }
};

inline void append_quoted(std::string &out, const std::string &text) {
  out += '"';
  constexpr char hex[] = "0123456789abcdef";
  std::size_t first = 0;
  for (std::size_t index = 0; index < text.size(); ++index) {
    const auto c = static_cast<unsigned char>(text[index]);
    if (c >= 32 && c != '"' && c != '\\') continue;
    out.append(text, first, index - first);
    if (c < 32) {
      out += "\\u00";
      out += hex[c >> 4];
      out += hex[c & 15];
    } else {
      out += '\\';
      out += static_cast<char>(c);
    }
    first = index + 1;
  }
  out.append(text, first, text.size() - first);
  out += '"';
}

inline std::string quote(const std::string &text) {
  std::string out;
  append_quoted(out, text);
  return out;
}

inline void append_json(std::string &out, const json &value) {
  switch (value.type) {
  case json::kind::null: out += "null"; return;
  case json::kind::boolean: out += value.boolean ? "true" : "false"; return;
  case json::kind::string: append_quoted(out, value.text); return;
  case json::kind::number: out += value.text; return;
  case json::kind::array: {
    out += '[';
    bool comma = false;
    for (const auto &item : value.array) {
      if (comma) out += ',';
      append_json(out, item);
      comma = true;
    }
    out += ']';
    return;
  }
  case json::kind::object: {
    out += '{';
    bool comma = false;
    for (const auto &[key, item] : value.object) {
      if (comma) out += ',';
      append_quoted(out, key);
      out += ':';
      append_json(out, item);
      comma = true;
    }
    out += '}';
    return;
  }
  }
  throw std::runtime_error("invalid JSON kind");
}

inline std::string dump(const json &value) {
  std::string out;
  append_json(out, value);
  return out;
}
} // namespace nil::detail

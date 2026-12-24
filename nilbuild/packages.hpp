#pragma once

// Source packages for nilbuild (NIL-0032).
//
// A project lists packages by git location and an exact tag or commit. The
// first resolution downloads each package into a shared cache keyed by commit,
// records the commit and a digest of the package's files in nil.lock.nildata,
// and adds the package's declared import roots to the compiler search path.
// Later builds use the locked commit, so a moved tag never changes a build
// silently, and the digest is checked on every use, so an edited cache copy is
// refused rather than compiled.
//
// Packages are source only in this profile: resolving one never runs code from
// it. Git runs with the external and file-descriptor transports disabled, and
// a package may not contain symbolic links or submodules.

#include "json.hpp"
#include "process.hpp"
#include "project_format.hpp"
#include "../common/content_digest.hpp"
#include "../common/private_directory.hpp"
#include "../common/tool_discovery.hpp"

#include <algorithm>
#include <cstdlib>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

namespace nilbuild::packages {
namespace fs = std::filesystem;

constexpr const char *lock_name = "nil.lock.nildata";
constexpr const char *manifest_name = "nil.package.nildata";
constexpr std::size_t max_packages = 128;

struct request {
  // `git` is the location git fetches from; `declared` is the text the
  // manifest wrote, which the lock keeps so it stays valid on other machines.
  std::string name, git, declared, kind, value;  // kind is "tag" or "commit"
  std::string requested_by;
};

struct package {
  std::string name, git, kind, value, commit, digest;  // git as declared
  fs::path directory;
  std::vector<fs::path> import_roots;
};

struct resolution {
  std::vector<package> packages;  // direct dependencies first, then breadth-first
};

inline bool valid_name(const std::string &name) {
  const auto letter_or_digit = [](unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
  };
  return !name.empty() && name.size() <= 128 && letter_or_digit(name.front()) &&
         std::all_of(name.begin(), name.end(), [&](unsigned char c) {
           return letter_or_digit(c) || c == '.' || c == '_' || c == '-';
         });
}

inline bool valid_commit(const std::string &value) {
  return value.size() == 40 && value.find_first_not_of("0123456789abcdef") == std::string::npos;
}

// Git's own reference rules are broader; this keeps tags that cannot be read
// as options, ranges, revision expressions or path tricks.
inline bool valid_tag(const std::string &value) {
  if (value.empty() || value.size() > 200 || value.front() == '-' || value.front() == '/' ||
      value.back() == '/' || value.back() == '.' || value.find("..") != std::string::npos ||
      value.find("@{") != std::string::npos || value.find("//") != std::string::npos)
    return false;
  return std::none_of(value.begin(), value.end(), [](unsigned char c) {
    return c <= ' ' || c == 0x7f || c == ':' || c == '~' || c == '^' || c == '?' ||
           c == '*' || c == '[' || c == '\\';
  });
}

inline bool starts_with(const std::string &text, const char *prefix) {
  return text.rfind(prefix, 0) == 0;
}

inline bool remote_location(const std::string &git) {
  return starts_with(git, "https://") || starts_with(git, "ssh://") ||
         (starts_with(git, "git@") && git.find(':') != std::string::npos);
}

// Remote locations pass through unchanged. A local repository is useful for
// development and tests; a relative path resolves against the manifest that
// names it.
inline std::string git_location(const std::string &git, const fs::path &base, bool allow_local,
                                const std::string &label) {
  if (git.empty() || git.front() == '-' || git.find("::") != std::string::npos ||
      std::any_of(git.begin(), git.end(), [](unsigned char c) { return c < ' ' || c == 0x7f; }))
    throw std::runtime_error(label + " is not an accepted git location: " + git);
  if (remote_location(git)) return git;
  if (starts_with(git, "http://") || starts_with(git, "git://"))
    throw std::runtime_error(label + " must use https, ssh or a local repository; unencrypted git locations are refused: " + git);
  if (git.find("://") != std::string::npos && !starts_with(git, "file://"))
    throw std::runtime_error(label + " uses an unsupported git transport: " + git);
  // A file:// URL means the same thing wherever it appears, so packages may use
  // one (for a local mirror, say). A bare path would be relative to the cache.
  if (starts_with(git, "file://")) return git;
  if (!allow_local)
    throw std::runtime_error(label + " names a local path, which only a project manifest may use; use a file:// URL: " + git);
  const fs::path path(git);
  return (path.is_absolute() ? path : base / path).lexically_normal().string();
}

inline std::vector<request> parse_requests(const json &value, const std::string &label,
                                           const fs::path &base, bool allow_local,
                                           const std::string &requested_by) {
  if (value.type != json::kind::array) throw std::runtime_error(label + " must be an array of objects");
  std::vector<request> result;
  for (const auto &item : value.array) {
    if (item.type != json::kind::object) throw std::runtime_error(label + " entries must be objects");
    for (const auto &field : item.object)
      if (field.first != "name" && field.first != "git" && field.first != "tag" && field.first != "commit")
        throw std::runtime_error("unknown " + label + " field: " + field.first);
    const auto text = [&](const char *key) -> std::optional<std::string> {
      if (!item.object.count(key)) return std::nullopt;
      const auto &field = item.at(key);
      if (field.type != json::kind::string || field.text.empty())
        throw std::runtime_error(label + "." + key + " must be a nonempty string");
      return field.text;
    };
    request entry;
    const auto name = text("name");
    const auto git = text("git");
    if (!name || !valid_name(*name))
      throw std::runtime_error(label + " entries need a name of ASCII letters, digits, '.', '_' or '-' starting with a letter or digit");
    if (!git) throw std::runtime_error(label + " entry " + *name + " needs a git location");
    const auto tag = text("tag");
    const auto commit = text("commit");
    if (static_cast<bool>(tag) == static_cast<bool>(commit))
      throw std::runtime_error(label + " entry " + *name + " needs exactly one of tag or commit");
    if (tag && !valid_tag(*tag)) throw std::runtime_error(label + " entry " + *name + " has an invalid tag: " + *tag);
    if (commit && !valid_commit(*commit))
      throw std::runtime_error(label + " entry " + *name + " needs a full 40-character lowercase commit");
    entry.name = *name;
    entry.git = git_location(*git, base, allow_local, label + " entry " + *name);
    entry.declared = *git;
    entry.kind = tag ? "tag" : "commit";
    entry.value = tag ? *tag : *commit;
    entry.requested_by = requested_by;
    if (std::any_of(result.begin(), result.end(), [&](const request &r) { return r.name == entry.name; }))
      throw std::runtime_error(label + " lists " + entry.name + " more than once");
    result.push_back(std::move(entry));
  }
  return result;
}

inline fs::path cache_root() {
  if (const char *configured = std::getenv("NIL_PACKAGE_CACHE"); configured && *configured) {
    const fs::path path(configured);
    if (!path.is_absolute()) throw std::runtime_error("NIL_PACKAGE_CACHE must be an absolute path");
    return path;
  }
#ifdef _WIN32
  if (const char *local = std::getenv("LOCALAPPDATA"); local && *local)
    return fs::path(local) / "nil" / "packages";
#else
  if (const char *cache = std::getenv("XDG_CACHE_HOME"); cache && *cache && fs::path(cache).is_absolute())
    return fs::path(cache) / "nil" / "packages";
  if (const char *home = std::getenv("HOME"); home && *home)
    return fs::path(home) / ".cache" / "nil" / "packages";
#endif
  throw std::runtime_error("cannot choose a package cache; set NIL_PACKAGE_CACHE to an absolute path");
}

// Digest of every regular file below the package directory, by relative path.
// Identical on every host because paths use '/' and checkouts disable line
// ending conversion.
inline std::string tree_digest(const fs::path &directory) {
  std::vector<std::pair<std::string, fs::path>> files;
  for (auto it = fs::recursive_directory_iterator(directory); it != fs::recursive_directory_iterator(); ++it) {
    const auto status = it->symlink_status();
    if (fs::is_symlink(status)) throw std::runtime_error("package contains a symbolic link: " + it->path().string());
    if (fs::is_directory(status)) continue;
    if (!fs::is_regular_file(status)) throw std::runtime_error("package contains a special file: " + it->path().string());
    files.emplace_back(it->path().lexically_relative(directory).generic_string(), it->path());
  }
  std::sort(files.begin(), files.end());
  std::string listing;
  for (const auto &[name, path] : files) listing += name + '\0' + nil::detail::file_digest(path) + '\n';
  return "sha256:" + nil::detail::content_digest(listing);
}

class fetcher {
  fs::path git_, cache_;

  std::string run(const std::vector<std::string> &arguments, const fs::path &directory,
                  const std::string &what) const {
    std::vector<std::string> command{git_.string(), "-c", "protocol.ext.allow=never",
                                     "-c", "protocol.fd.allow=never", "-c", "core.autocrlf=false",
                                     "-c", "core.symlinks=false", "-c", "advice.detachedHead=false"};
    command.insert(command.end(), arguments.begin(), arguments.end());
    process_options options;
    options.close_stdin = true;  // never wait on a credential prompt
    options.time_limit = std::chrono::minutes(10);
    const auto result = execute_many({{command, directory}}, 1, options).front();
    if (result.cancelled) throw std::runtime_error(what + " was cancelled");
    if (result.timed_out) throw std::runtime_error(what + " timed out");
    if (!result.started || result.status != 0) {
      auto message = result.error;
      while (!message.empty() && (message.back() == '\n' || message.back() == '\r')) message.pop_back();
      throw std::runtime_error(what + " failed" + (message.empty() ? "" : ": " + message));
    }
    return result.output;
  }

public:
  explicit fetcher(const fs::path &caller) {
    const auto git = nil::detail::executable_on_path("git", caller);
    if (!git) throw std::runtime_error("packages need git on PATH");
    git_ = *git;
    cache_ = cache_root();
  }

  fs::path location(const std::string &commit) const { return cache_ / "git" / commit; }

  // Returns the commit that was checked out. A commit request downloads only
  // that commit; a tag request records whatever commit the tag names now.
  // `use_cache` lets a locked commit reuse its cached copy, which the caller
  // then checks against the lock's digest. Without a lock there is nothing to
  // check a cached copy against, so it is downloaded again and replaces a
  // cached copy that differs.
  std::string fetch(const request &entry, bool use_cache) const {
    if (use_cache && entry.kind == "commit" && fs::is_directory(location(entry.value))) return entry.value;
    std::error_code error;
    fs::create_directories(cache_ / "git", error);
    if (error) throw std::runtime_error("cannot create the package cache " + (cache_ / "git").string() + ": " + error.message());
    const auto staging = nil::detail::create_private_directory(cache_ / "git", ".fetch-");
    try {
      std::cerr << "nilbuild: fetching " << entry.name << " (" << entry.kind << ' ' << entry.value
                << ") from " << entry.git << '\n';
      const auto label = "fetching package " + entry.name;
      run({"init", "-q", staging.string()}, cache_, label);
      run({"fetch", "-q", "--depth", "1", "--no-tags", "--", entry.git,
           entry.kind == "tag" ? "refs/tags/" + entry.value : entry.value}, staging, label);
      // Refuse links and submodules from the fetched tree, before anything is
      // written to disk.
      const auto files = run({"ls-tree", "-r", "-z", "--full-tree", "FETCH_HEAD"}, staging, label);
      for (std::size_t start = 0; start < files.size();) {
        auto end = files.find('\0', start);
        if (end == std::string::npos) end = files.size();
        const auto record = files.substr(start, end - start);
        if (starts_with(record, "120000 ")) throw std::runtime_error("package " + entry.name + " contains a symbolic link, which packages may not");
        if (starts_with(record, "160000 ")) throw std::runtime_error("package " + entry.name + " contains a submodule, which packages may not");
        start = end + 1;
      }
      run({"checkout", "-q", "--detach", "FETCH_HEAD"}, staging, label);
      auto commit = run({"rev-parse", "HEAD"}, staging, label);
      while (!commit.empty() && (commit.back() == '\n' || commit.back() == '\r')) commit.pop_back();
      if (!valid_commit(commit)) throw std::runtime_error(label + " produced an unexpected commit name");
      if (entry.kind == "commit" && commit != entry.value)
        throw std::runtime_error(label + " checked out " + commit + " instead of " + entry.value);
      fs::remove_all(staging / ".git");
      const auto target = location(commit);
      if (fs::exists(target) && tree_digest(target) != tree_digest(staging)) {
        std::cerr << "nilbuild: replacing a changed cached copy of " << entry.name << " at " << commit << '\n';
        fs::remove_all(target);
      }
      if (fs::exists(target)) fs::remove_all(staging);
      else {
        fs::rename(staging, target, error);
        if (error) {
          fs::remove_all(staging);
          if (!fs::is_directory(target)) throw std::runtime_error("cannot store package " + entry.name + ": " + error.message());
        }
      }
      return commit;
    } catch (...) {
      std::error_code ignored;
      fs::remove_all(staging, ignored);
      throw;
    }
  }
};

inline std::optional<json> read_document(const fs::path &file) {
  std::error_code error;
  if (!fs::is_regular_file(file, error)) return std::nullopt;
  std::ifstream input(file, std::ios::binary);
  std::string text((std::istreambuf_iterator<char>(input)), std::istreambuf_iterator<char>());
  if (!input && !input.eof()) throw std::runtime_error("cannot read " + file.string());
  return parse_project_document(text, file);
}

struct manifest {
  std::vector<fs::path> import_roots;
  std::vector<request> dependencies;
};

inline manifest read_manifest(const fs::path &directory, const std::string &expected) {
  const auto file = directory / manifest_name;
  const auto document = read_document(file);
  if (!document) throw std::runtime_error("package " + expected + " has no " + manifest_name);
  const auto &data = *document;
  if (data.type != json::kind::object) throw std::runtime_error(file.string() + " must be an object");
  for (const auto &field : data.object)
    if (field.first != "schema" && field.first != "name" && field.first != "importPaths" &&
        field.first != "dependencies" && field.first != "description" && field.first != "license")
      throw std::runtime_error("unknown package field in " + expected + ": " + field.first);
  const auto text = [&](const char *key) {
    if (!data.object.count(key) || data.at(key).type != json::kind::string)
      throw std::runtime_error("package " + expected + " needs a text " + key);
    return data.at(key).text;
  };
  if (text("schema") != "nil.package.v1") throw std::runtime_error("package " + expected + " must use schema nil.package.v1");
  if (text("name") != expected)
    throw std::runtime_error("package requested as " + expected + " calls itself " + data.at("name").text);
  manifest result;
  std::vector<std::string> roots{"."};
  if (data.object.count("importPaths")) {
    const auto &list = data.at("importPaths");
    if (list.type != json::kind::array || list.array.empty())
      throw std::runtime_error("package " + expected + " importPaths must be a nonempty array");
    roots.clear();
    for (const auto &item : list.array) {
      if (item.type != json::kind::string || item.text.empty())
        throw std::runtime_error("package " + expected + " importPaths must hold nonempty strings");
      roots.push_back(item.text);
    }
  }
  for (const auto &root : roots) {
    const auto relative = fs::path(root).lexically_normal();
    if (relative.is_absolute() || relative.has_root_name() || (!relative.empty() && *relative.begin() == ".."))
      throw std::runtime_error("package " + expected + " import path must stay inside the package: " + root);
    const auto path = (directory / relative).lexically_normal();
    if (!fs::is_directory(path)) throw std::runtime_error("package " + expected + " import path is not a directory: " + root);
    if (std::find(result.import_roots.begin(), result.import_roots.end(), path) == result.import_roots.end())
      result.import_roots.push_back(path);
  }
  if (data.object.count("dependencies"))
    result.dependencies = parse_requests(data.at("dependencies"), "package " + expected + " dependencies",
                                         directory, false, expected);
  return result;
}

inline std::map<std::string, package> read_lock(const fs::path &file) {
  std::map<std::string, package> result;
  const auto document = read_document(file);
  if (!document) return result;
  const auto &data = *document;
  const auto bad = [&](const std::string &why) {
    return std::runtime_error(file.string() + " is not a valid lock file (" + why + "); delete it to resolve again");
  };
  if (data.type != json::kind::object || !data.object.count("schema") ||
      data.at("schema").type != json::kind::string || data.at("schema").text != "nil.lock.v1")
    throw bad("schema must be nil.lock.v1");
  if (!data.object.count("packages") || data.at("packages").type != json::kind::array) throw bad("packages must be an array");
  for (const auto &item : data.at("packages").array) {
    if (item.type != json::kind::object) throw bad("entries must be objects");
    package entry;
    for (const auto *key : {"name", "git", "commit", "digest"}) {
      if (!item.object.count(key) || item.at(key).type != json::kind::string) throw bad(std::string("missing ") + key);
    }
    entry.name = item.at("name").text;
    entry.git = item.at("git").text;
    entry.commit = item.at("commit").text;
    entry.digest = item.at("digest").text;
    if (item.object.count("tag") && item.at("tag").type == json::kind::string) { entry.kind = "tag"; entry.value = item.at("tag").text; }
    else { entry.kind = "commit"; entry.value = entry.commit; }
    if (!valid_name(entry.name) || !valid_commit(entry.commit) || !starts_with(entry.digest, "sha256:"))
      throw bad("invalid entry " + entry.name);
    result[entry.name] = entry;
  }
  return result;
}

inline std::string lock_text(const std::vector<package> &packages) {
  auto sorted = packages;
  std::sort(sorted.begin(), sorted.end(), [](const package &a, const package &b) { return a.name < b.name; });
  auto document = json::map();
  document.object["schema"] = json::str("nil.lock.v1");
  document.object["packages"] = json::list();
  for (const auto &entry : sorted) {
    auto item = json::map();
    item.object["name"] = json::str(entry.name);
    item.object["git"] = json::str(entry.git);
    if (entry.kind == "tag") item.object["tag"] = json::str(entry.value);
    item.object["commit"] = json::str(entry.commit);
    item.object["digest"] = json::str(entry.digest);
    document.object["packages"].array.push_back(std::move(item));
  }
  return serialize_project_document(document, "nildata");
}

// Resolve a project's packages. Unless `update` is set, a package whose lock
// entry still matches its request keeps the locked commit and digest.
// `locked_only` refuses any change to the lock file instead of writing it.
inline resolution resolve(const std::vector<request> &direct, const fs::path &project_directory,
                          const fs::path &caller, bool update, bool locked_only) {
  resolution result;
  const auto lock_file = project_directory / lock_name;
  if (direct.empty()) return result;
  const auto previous = update ? std::map<std::string, package>{} : read_lock(lock_file);
  const fetcher source(caller);
  std::map<std::string, std::size_t> chosen;
  std::deque<request> queue(direct.begin(), direct.end());
  while (!queue.empty()) {
    const auto entry = queue.front();
    queue.pop_front();
    if (const auto found = chosen.find(entry.name); found != chosen.end()) {
      const auto &existing = result.packages[found->second];
      if (existing.git != entry.declared || existing.kind != entry.kind || existing.value != entry.value)
        throw std::runtime_error("package " + entry.name + " is requested as " + existing.kind + ' ' + existing.value +
                                 " from " + existing.git + " and as " + entry.kind + ' ' + entry.value + " from " +
                                 entry.git + " (by " + entry.requested_by + "); request one revision everywhere");
      continue;
    }
    if (result.packages.size() >= max_packages) throw std::runtime_error("a project may use at most 128 packages");
    package chosen_package;
    chosen_package.name = entry.name;
    chosen_package.git = entry.declared;
    chosen_package.kind = entry.kind;
    chosen_package.value = entry.value;
    const auto lock = previous.find(entry.name);
    const bool reuse = lock != previous.end() && lock->second.git == entry.declared &&
                       lock->second.kind == entry.kind && lock->second.value == entry.value;
    if (reuse) {
      request exact = entry;
      exact.kind = "commit";
      exact.value = lock->second.commit;
      chosen_package.commit = source.fetch(exact, true);
      chosen_package.digest = tree_digest(source.location(chosen_package.commit));
      if (chosen_package.digest != lock->second.digest)
        throw std::runtime_error("package " + entry.name + " at " + chosen_package.commit + " does not match the digest in " +
                                 lock_file.string() + "; its cached copy at " + source.location(chosen_package.commit).string() +
                                 " was changed, or the lock was edited. Delete that folder to download it again.");
    } else {
      if (locked_only) throw std::runtime_error(lock_file.string() + " does not lock " + entry.name + " as requested; run nilbuild fetch");
      chosen_package.commit = source.fetch(entry, false);
      chosen_package.digest = tree_digest(source.location(chosen_package.commit));
    }
    chosen_package.directory = source.location(chosen_package.commit);
    const auto details = read_manifest(chosen_package.directory, entry.name);
    chosen_package.import_roots = details.import_roots;
    for (const auto &dependency : details.dependencies) queue.push_back(dependency);
    chosen[entry.name] = result.packages.size();
    result.packages.push_back(std::move(chosen_package));
  }
  const auto text = lock_text(result.packages);
  std::string existing;
  if (fs::is_regular_file(lock_file)) {
    std::ifstream input(lock_file, std::ios::binary);
    existing.assign((std::istreambuf_iterator<char>(input)), std::istreambuf_iterator<char>());
  }
  if (existing != text) {
    if (locked_only) throw std::runtime_error(lock_file.string() + " is out of date; run nilbuild fetch");
    const auto temporary = project_directory / (std::string(lock_name) + ".tmp");
    {
      std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
      output << text;
      if (!output) throw std::runtime_error("cannot write " + temporary.string());
    }
    fs::rename(temporary, lock_file);
  }
  return result;
}
} // namespace nilbuild::packages

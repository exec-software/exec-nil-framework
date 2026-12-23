@pragma once
# Secret scanning.
#
# Every rule is declared as prose rather than written as a regular expression
# string. That is not decoration. A secret-detection rule is a security
# control, and a control nobody can review is a control nobody HAS reviewed.
# The compiler validates each declaration and hands back the equivalent
# pattern source, so a reviewer reads the intent and the engine gets the regex
# from the same place.
#
# Matching is byte-oriented and case-sensitive, and runs per line, so a finding
# carries a real line and column instead of a byte offset into a whole file.
#
# False positives are expected and cheap: a reviewer glances. A missed
# credential is not cheap. Where a rule has to choose, it over-reports, and the
# suppression comment below is how a caller says "I looked."

module nilcheck.secrets

import nil.std.core
import nil.std.collections
import nil.std.text
import nilcheck.findings


# =============================================================================
# The rules
# =============================================================================

# GitHub personal access token, classic. A fixed prefix and at least 36 more.
pattern github_classic_token
    literal "ghp_"
    capture body matching between 36 and 255 begin pattern
        either ascii letters or ascii digits
    end pattern
end pattern

# The other classic GitHub token families share a shape: two letters, then the
# same body. Kept separate from the PAT rule so a report can say which kind.
pattern github_other_token
    literal "gh"
    either literal "o" or literal "u" or literal "s" or literal "r"
    literal "_"
    capture body matching between 36 and 255 begin pattern
        either ascii letters or ascii digits
    end pattern
end pattern

# GitHub fine-grained PAT. Longer, and underscores appear inside the body.
pattern github_fine_grained_token
    literal "github_pat_"
    capture body matching between 22 and 255 begin pattern
        either ascii letters or ascii digits or literal "_"
    end pattern
end pattern

# AWS access key id. The prefix set is fixed and the remainder is exactly 16.
pattern aws_access_key
    either literal "AKIA" or literal "ASIA" or literal "AGPA" or literal "AIDA"
    capture body matching exactly 16 begin pattern
        either character from "A" through "Z" or ascii digits
    end pattern
end pattern

# A Slack token. xox followed by the kind letter and a dash.
pattern slack_token
    literal "xox"
    either literal "b" or literal "p" or literal "a" or literal "s"
        or literal "r" or literal "e"
    literal "-"
    capture body matching between 10 and 255 begin pattern
        either ascii letters or ascii digits or literal "-"
    end pattern
end pattern

# A PEM private key header. The one rule here with no false-positive story
# worth worrying about: this string in a file means a key is in a file.
pattern private_key_header
    literal "-----BEGIN "
    optional begin pattern
        either literal "RSA " or literal "EC " or literal "DSA "
            or literal "OPENSSH " or literal "PGP "
    end pattern
    literal "PRIVATE KEY"
end pattern

# A JSON Web Token. Three base64url segments; the first decodes to a header, so
# in practice it starts with eyJ.
#
# `one or more` rather than a counted bound: counted repetition unrolls against
# a 16384-instruction budget, and two bounded segments over a four-way class
# exhausted it. The closing "." is not in the class, so the capture still stops
# where it should.
pattern json_web_token
    literal "eyJ"
    capture header matching one or more begin pattern
        either ascii letters or ascii digits or literal "-" or literal "_"
    end pattern
    literal "."
    capture payload matching one or more begin pattern
        either ascii letters or ascii digits or literal "-" or literal "_"
    end pattern
    literal "."
end pattern

# Credentials inside a URL.  nilcheck:allow secret.url-credentials
# The shape is scheme, then a user and a secret separated by a colon,
# then an at-sign and the host.
pattern url_credentials
    literal "://"
    capture user matching between 1 and 128 begin pattern
        either ascii letters or ascii digits or literal "-" or literal "."
            or literal "_" or literal "%"
    end pattern
    literal ":"
    capture secret matching between 1 and 128 begin pattern
        either ascii letters or ascii digits or literal "-" or literal "."
            or literal "_" or literal "%" or literal "+"
    end pattern
    literal "@"
end pattern

# An assignment whose name says secret and whose value is a non-empty literal.
#
# This is the broad one, and it is the reason the suppression comment exists.
# It deliberately does not try to judge whether the value looks like a real
# credential: "password = hunter2" and "password = {{ vault }}" are
# indistinguishable to a pattern, and only one of them is safe. A human
# decides.  nilcheck:allow secret.assigned-credential
pattern assigned_credential
    either literal "password" or literal "passwd" or literal "secret"
        or literal "api_key" or literal "apikey" or literal "api-key"
        or literal "token" or literal "auth" or literal "credential"
        or literal "private_key" or literal "access_key"
    zero or more ascii whitespace
    # An optional type annotation. The annotated form
    #   const api_key: text = "..."  nilcheck:allow secret.assigned-credential
    # is the idiomatic Ny declaration and the bare `name = "..."` form is the
    # exception, so without this the rule missed almost every declaration in
    # the language it is meant to scan. The line above suppresses the rule it
    # is an example of; that is the mechanism working, not a hole in it.
    optional begin pattern
        literal ":"
        zero or more ascii whitespace
        one or more begin pattern
            either ascii letters or ascii digits or literal "_"
                or literal "<" or literal ">"
        end pattern
        zero or more ascii whitespace
    end pattern
    either literal "=" or literal ":"
    zero or more ascii whitespace
    either literal "\"" or literal "'"
    capture secret matching one or more begin pattern
        either ascii letters or ascii digits or literal "-" or literal "_"
            or literal "." or literal "/" or literal "+" or literal "="
    end pattern
    either literal "\"" or literal "'"
end pattern


# =============================================================================
# Rule records
# =============================================================================

# One secret rule, ready to run.
#
# `source` rather than a compiled Pattern so that a profile-supplied rule and a
# built-in rule are the same kind of thing, compiled through the same call.
pub struct SecretRule
    id: text
    severity: text
    message: text
    source: text
end struct

fn rule(id: text, severity: text, message: text, source: text) -> SecretRule
    return SecretRule { id: id, severity: severity, message: message, source: source }
end fn

# The built-in rules, in the order they are reported.
#
# Ordered most-specific first so that a line holding a real GitHub token is
# reported as that rather than as a generic assignment. Both still fire; the
# specific one is simply read first.
pub fn builtin_rules() -> vec<SecretRule>
    let mut rules = vec_new<SecretRule>()
    rules = vec_push(rules, rule("secret.github-token",
        "error", "a GitHub personal access token is present in the source",
        github_classic_token))
    rules = vec_push(rules, rule("secret.github-app-token",
        "error", "a GitHub app or OAuth token is present in the source",
        github_other_token))
    rules = vec_push(rules, rule("secret.github-fine-grained-token",
        "error", "a fine-grained GitHub token is present in the source",
        github_fine_grained_token))
    rules = vec_push(rules, rule("secret.aws-access-key",
        "error", "an AWS access key id is present in the source",
        aws_access_key))
    rules = vec_push(rules, rule("secret.slack-token",
        "error", "a Slack token is present in the source",
        slack_token))
    rules = vec_push(rules, rule("secret.private-key",
        "error", "a private key block is present in the source",
        private_key_header))
    rules = vec_push(rules, rule("secret.json-web-token",
        "warning", "a JSON Web Token is present in the source",
        json_web_token))
    rules = vec_push(rules, rule("secret.url-credentials",
        "error", "a URL carries a username and password",
        url_credentials))
    rules = vec_push(rules, rule("secret.assigned-credential",
        "warning", "an assignment named for a credential has a literal value",
        assigned_credential))
    return rules
end fn

# Web server boundary tests · 12 November 2026

Matrix handles request framing, preconditions, ranges and response
construction. The runtime supplies a single byte snapshot with a matching
digest and modification time. Test an equal-size edit with its timestamp
restored so a timestamp-only implementation cannot pass.

Framework `93515c3` passed 87 filesystem checks on Linux and each Mac and
90 on Windows. The language checks covered eight successful observations,
four wrong-type refusals, two interpreter byte-text cases and six native
refusals under the November contract. The LLVM-disabled jobs alone could
not establish the native result. [Both Macs passed the native campaign](https://github.com/exec-software/exec-nil-framework/actions/runs/43162404951).

At web `4bcb43f`, the [four-host run](https://github.com/exec-software/exec-nil-framework-web/actions/runs/43162279298)
recorded 1,128 unit, 16 oracle, 38 wire and 15 static checks per host.
Byte-exact CSS fixtures required LF checkout. The Windows timeout oracle
accepted Winsock closure 10053 only within the 19–25 second window after
continuous readiness checks. Process cleanup remained a pass condition.

The [December byte-conversion update](2026-12-26-native-byte-conversions.md)
changed the native text boundary.

## Component notes

- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/2026-11-12-web-server-boundaries.md) — One file observation for HTTP responses

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-12-web-server-boundaries.md`

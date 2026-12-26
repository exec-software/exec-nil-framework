# Class handles in Result and Option

A settings reader returning `Result<Store, text>` exposed two independent
assumptions. The checker inferred `any` for a fresh constructor, while
the loader treated every enum as an untyped value. Replacing the class
with a record hid both problems. Keep a class fixture that mutates an
alias and observes the change through a second handle.

## Frontend contract

Use the destination type for a fresh enum constructor. Check the owner
and active arm against the declaration before binding type parameters.
Check every argument, including the non-class arm. Existing containers
stay invariant. A generic alias or a matching record layout cannot grant
a class conversion.

## NIL contract

Emit a complete concrete enum declaration and retain its identity through
locals, parameters, fields and returns. For a class-bearing choice, the
emitter tests the tag on a stored local, branches on failure and reloads
that same local on success immediately before unpacking. The loader checks
the schema, tag, payload and local together. The existing instruction
format needs no new opcode.

The [language tests](../tests/tools/class_result.py) exercise source
analysis, all execution routes and failed builds over existing artifacts.
The [loader tests](../tests/class_vm_tests.cpp) separately verify the
serialized contract. Preserve both sets of checks when changing how a
frontend lowers matches.

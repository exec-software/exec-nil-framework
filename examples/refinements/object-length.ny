import nil.std.core

@range(0, 4096, "try_length")
struct ObjectLength
    amount: i64
end struct

fn show_size(length: ObjectLength) -> void
    println(length.amount)
end fn

fn inspect_size(candidate: i64) -> void
    match try_length(candidate)
        Option.Some(length) -> show_size(length)
        Option.None -> println("outside range")
    end match
end fn

fn main() -> i32
    let empty = ObjectLength { amount: 0 }
    show_size(empty)
    inspect_size(-1)
    inspect_size(4096)
    inspect_size(4097)
    return 0
end fn

@test
@generate(4099)
fn checked_length(raw: i64) -> void
    let candidate = raw - 1
    match try_length(candidate)
        Option.Some(item) ->
            assert.true(candidate >= 0)
            assert.true(candidate <= 4096)
            assert.equal(item.amount, candidate)
        Option.None ->
            assert.true(candidate < 0 or candidate > 4096)
    end match
end fn

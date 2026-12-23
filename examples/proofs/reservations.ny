# A group books all its seats together or keeps the original availability.
fn seats_after(available: i64, requested: i64) -> i64
    assert property(balance, balance >= 0)
    assert property(balance, balance <= available when available >= 0)
    assert property(balance, balance == available - requested when requested > 0 and requested <= available)
    assert property(balance, balance == available when available >= 0 and (requested <= 0 or requested > available))
    if available <= 0 then
        return 0
    end if
    if requested <= 0 or requested > available then
        return available
    end if
    let remaining = available - requested
    return remaining
end fn

fn can_reserve(available: i64, requested: i64) -> bool
    assert property(accepted, accepted == (requested > 0 and requested <= available))
    if requested <= 0 then
        return false
    end if
    return requested <= available
end fn

fn main() -> i32
    println("Seats after booking 3 of 8")
    println(seats_after(8, 3))
    println("Seats after requesting 9 of 8")
    println(seats_after(8, 9))
    println("Can a group book the last 8 seats?")
    if can_reserve(8, 8) then
        println("yes")
    end if
    return 0
end fn

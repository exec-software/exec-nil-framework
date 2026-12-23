import nil.std.core

enum Status
    Idle
    Ready(i32)
end enum

fn pull(ref calls: i32) -> Option<i32>
    calls = calls + 1
    if calls > 3 then
        return Option.None
    end if
    return Option.Some(calls)
end fn

fn main() -> i32
    let mut calls: i32 = 0
    let item = 101
    while let Option.Some(item) = pull(ref calls)
        if item == 2 then
            continue
        end if
        println(item)
    end while
    println(calls)
    println(item)

    calls = 0
    while let nil::std::core::Option::Some(_) = pull(ref calls) do
        break
    end while
    println(calls)

    let mut state: Status = Status.Idle
    while let Status::Idle = state
        state = Status.Ready(7)
    end while
    while let Status.Ready(batch) = state
        switch batch
            case 7: println(batch)
            default: println(batch + 1); break
        end switch
        state = Status.Idle
    end while
    while let Status.Ready(unreachable) = state
        return 9
    end while
    println("done")
    return 0
end fn

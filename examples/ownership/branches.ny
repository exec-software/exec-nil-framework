# Return the left channel directly or downmix the two channels to mono.
fn downmix(left: i64, right: i64, bypass: bool) -> i64
    let mut frame = owned<i64>(2)
    frame[0] = left
    frame[1] = right
    if bypass then
        let original = owned_move(frame)
        return original[0]
    else
        let writer = owned_borrow_mut(frame)
        writer[0] = (writer[0] + writer[1]) / 2
    end if

    # The exclusive view has expired on the only path that reaches here.
    let mixed = owned_borrow(frame)
    return mixed[0]
end fn

fn main() -> i32
    println(downmix(20, 40, true))
    println(downmix(20, 40, false))
    return 0
end fn

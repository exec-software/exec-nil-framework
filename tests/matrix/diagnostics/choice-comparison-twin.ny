enum comparison_state
    ready
end enum

fn main() -> i32
    let left: comparison_state = comparison_state.ready
    let right: comparison_state = comparison_state.ready
    println(left == right)
    return 0
end fn

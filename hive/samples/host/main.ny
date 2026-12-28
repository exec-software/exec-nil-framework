import accumulator

let mut total: i64 = 0

fn main() -> i32
    total = accumulator::advance(total, 3)
    println(total)
    return 0
end fn

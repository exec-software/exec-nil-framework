# Return the first negative reading's index, or the length when none is negative.
pub fn first_negative(items: array<i64>) -> i64
    assert property(found, found >= 0 and found <= items.len())
    assert property(found, found == items.len() or items[found] < 0)
    let mut index: i64 = 0
    while index < items.len()
        assert property(index >= 0)
        assert property(index <= items.len())
        if items[index] < 0 then
            return index
        end if
        index = index + 1
    end while
    return index
end fn

fn main() -> i32
    let readings: array<i64> = [12 as i64, 0, -3, -8]
    let normal: array<i64> = [0 as i64, 5, 8]
    let empty: array<i64> = []
    println("First negative index")
    println(first_negative(readings))
    println("No negative reading")
    println(first_negative(normal))
    println("Empty input")
    println(first_negative(empty))
    return 0
end fn

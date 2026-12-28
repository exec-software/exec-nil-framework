module vectorfield
import nil.std.collections
struct Plain
    a: i32
    b: text
end struct
struct Holder
    names: vec<text>
    rows: vec<Plain>
end struct
fn main() -> i32
    let mut names = vec_new<text>()
    names = vec_push(names, "hi")
    let mut rows = vec_new<Plain>()
    rows = vec_push(rows, Plain { a: 1, b: "x" })
    let h = Holder { names: names, rows: rows }
    println(vec_length(h.names))
    println(vec_length(h.rows))
    println(h.names.items[0])
    let row = h.rows.items[0]
    println(row.a)
    println(row.b)
    return 0
end fn

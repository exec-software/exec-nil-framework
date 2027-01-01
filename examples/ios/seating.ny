module seating

pub fn available(rows: i32, per_row: i32, held: i32) -> i32
    return rows * per_row - held
end fn

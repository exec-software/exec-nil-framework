module nil.tests.database_readonly

import nil.std.db
import nil.std.system.std_sys

fn main() -> i32
    if not db_available("sqlite-readonly") then return 77 end if
    let opened = db_open("sqlite-readonly", nil::std::system::arg(0), 1000)
    if opened.is_error() then panic(opened.unwrap_error()) end if
    let db = opened.unwrap()
    let rows = db_execute(db, "SELECT name FROM sample WHERE id = ?1", ["2"], [false], 1000).unwrap()
    if db_rows(rows).unwrap() != 1 then return 1 end if
    println(db_cell(rows, 0, 0).unwrap())
    if db_release(rows).unwrap() != 1 then return 2 end if
    if db_execute(db, "DELETE FROM sample WHERE id = ?1", ["2"], [false], 1000).is_ok() then return 3 end if
    if db_close(db).unwrap() != 1 then return 4 end if
    return 0
end fn

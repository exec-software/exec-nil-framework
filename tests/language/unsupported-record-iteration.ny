module conformance.unsupported_record_iteration

import nil.std.core

struct IndexedRecord
    item: i64
end struct

impl IndexedRecord
    fn length(self) -> i64
        return 1
    end fn

    fn get(self, index: i64) -> Option<i64>
        if index == 0 then return Option.Some(self.item) end if
        return Option.None
    end fn
end impl

fn main() -> i32
    let record = IndexedRecord { item: 7 }
    println(record.length())
    println(record.get(0).unwrap())
    for item in record
        println(item)
    end for
    return 0
end fn

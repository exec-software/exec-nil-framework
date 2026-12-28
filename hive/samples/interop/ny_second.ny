module ny_second

import hive_leaf

pub fn relay(raw: i64) -> i64
    return hive_leaf::relay(raw) * 10 + 1
end fn

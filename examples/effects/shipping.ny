# Charge 500 cents for the first kilogram, then 125 per started half kilogram.
fn extra_steps(grams: i64) -> i64
    if grams <= 1000 then
        return 0
    end if
    return (grams - 1000 + 499) / 500
end fn

# Invalid weights get no quote. Express service adds 350 cents.
@effects(none)
pub fn shipping_cents(grams: i64, express: bool) -> i64
    if grams <= 0 or grams > 20000 then
        return -1
    end if
    let base_fee = 500 + 125 * extra_steps(grams)
    if express then
        return base_fee + 350
    end if
    return base_fee
end fn

@effects(output)
fn show_quote(grams: i64, express: bool)
    println(shipping_cents(grams, express))
end fn

fn main() -> i32
    show_quote(1000, false)
    show_quote(1001, false)
    show_quote(1500, true)
    show_quote(1501, true)
    show_quote(20000, false)
    show_quote(20001, true)
    return 0
end fn

# Print the millisecond timestamps when a flashing beacon is on.
trait Iterator
    type Item
    fn current(self) -> Self::Item
    fn advance(mut self, amount: i64) -> void

    fn stride(self) -> i64
        return 1
    end fn

    fn take(mut self) -> Item
        let sample: Item = self.current()
        self.advance(self.stride())
        return sample
    end fn
end trait

struct Timeline
    millis: i64
end struct

impl Iterator for Timeline
    type Item = i64

    fn current(self) -> i64
        return self.millis
    end fn

    fn advance(mut self, amount: i64) -> void
        self.millis = self.millis + amount
    end fn

    fn stride(self) -> i64
        return 250
    end fn
end impl

struct Beacon
    phase: i64
end struct

impl Iterator for Beacon
    type Item = bool

    fn current(self) -> bool
        return self.phase % 2 == 0
    end fn

    fn advance(mut self, amount: i64) -> void
        self.phase = self.phase + amount
    end fn
end impl

fn main() -> i32
    let mut ticks = Timeline { millis: 125 }
    let mut lamp = Beacon { phase: 0 }
    for frame in range(6)
        let stamp = ticks.take()
        if lamp.take() then
            println(stamp)
        end if
    end for
    return 0
end fn

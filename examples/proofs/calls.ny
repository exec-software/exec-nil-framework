# Invalid packet lengths have no usable payload.
pub fn payload_size(packet: i64, header: i64) -> i64
    assert property(size, size >= 0)
    assert property(size, size == packet - header when header >= 0 and header <= packet)
    assert property(size, size == 0 when header < 0 or header > packet)
    if header < 0 or header > packet then
        return 0
    end if
    return subtract_header(packet, header)
end fn

# The caller proves both requirements before subtracting.
fn subtract_header(packet: i64, header: i64) -> i64
    where (header >= 0)
    where (header <= packet)
    assert property(size, size == packet - header)
    return packet - header
end fn

fn main() -> i32
    println("Payload bytes in a 1500-byte packet")
    println(payload_size(1500, 20))
    println("Packet shorter than its header")
    println(payload_size(8, 20))
    println("Negative header length")
    println(payload_size(100, -1))
    return 0
end fn

module nil.tests.raster_info

import nil.std.core
import nil.std.image.raster
import nil.std.security.base64

fn image(data: text) -> Result<nil::std::image::EncodedImage, text>
    return nil::std::image::inspect_png_jpeg(nil::std::security::decode_base64_bytes(data).unwrap(), 16384, 40000000)
end fn

fn main() -> i32
    # Header fixtures only. The application runs the independent decoder when displaying an image.
    let png = image("iVBORw0KGgoAAAANSUhEUgAAABAAAAAYCAYAAADzoH0MAAAAGmZjVEwAAAAAAAAACwAAABAAAAAFAAAACAABAB4AAINkhooAAAAASUVORK5CYII=").unwrap()
    if png.media_type != "image/png" or png.width != 16 or png.height != 24 then return 1 end if
    let jpeg = image("/9j/4AAEQUL/wAALCAHIAHsBAREA/9k=").unwrap()
    if jpeg.media_type != "image/jpeg" or jpeg.width != 123 or jpeg.height != 456 then return 2 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAABAAAAAYCAYAAADzoH0MAAAAGmZjVEwAAAAAAAAACwAAABAAAAAGAAAACAABAB4AABqG4IsAAAAASUVORK5CYII=").is_ok() then return 3 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAABAAAAAYCAYAAADzoH0MAAAAGmZjVEwAAAAAAABAAQAAABgAAAAAAAAAAAABAB4AAEa4E0oAAAAASUVORK5CYII=").is_ok() then return 4 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAAAAAAAAYCAYAAADUDvzkAAAAAElFTkSuQmCC").is_ok() then return 5 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAHUwAAB1MCAYAAACk/CXpAAAAAElFTkSuQmCC").is_ok() then return 6 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAQAEAAAAYCAYAAADthI41AAAAAElFTkSuQmCC").is_ok() then return 7 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAABAAAAAYCAYAAADzoH0MAAAAAElFTg==").is_ok() then return 8 end if
    if image("iVBORw0KGgoAAAANSUhEUgAAABAAAAAYCAYAAADzoH0MAAAAAmZjVEx4eDUqptgAAAAASUVORK5CYII=").is_ok() then return 9 end if
    if image("/9j/4AAEQUL/wAALCAAU//8BAREA/9k=").is_ok() then return 10 end if
    if image("/9j/4AAEQUL/wAALCA==").is_ok() then return 11 end if
    if image("PGh0bWw+").is_ok() then return 12 end if
    if image("").is_ok() then return 13 end if
    if image("iVBORw0KGgo=").is_ok() then return 14 end if
    println("PNG and JPEG bounds verified")
    return 0
end fn

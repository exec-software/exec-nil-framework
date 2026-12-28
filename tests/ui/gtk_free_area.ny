# Two overlapping panes on an isolated GTK display. The driver clicks the
# same point twice, first with one pane in front, then with the other.
module tests.gtk_free_area
import nil.std.core.option
import nil.std.core.result
import nil.std.io.console
import nil.std.threading
import nil.std.ui

fn wait_size(host: Window, pane: Widget, width: i64, height: i64) -> bool
    let mut tick: i32 = 0
    while tick < 600
        if poll_event(host).is_error() then return false end if
        if widget_width(pane).unwrap_or(-1) == width and widget_height(pane).unwrap_or(-1) == height then
            return true
        end if
        nil::std::threading::sleep_ms(5)
        tick = tick + 1
    end while
    return false
end fn

fn expect_click(host: Window, button: Widget, marker: text) -> bool
    println(marker)
    nil::std::io::flush()
    let mut tick: i32 = 0
    while tick < 1200
        let pending = poll_event(host).unwrap()
        if pending.is_some() then
            let notice = pending.unwrap()
            if is_click(notice) then return event_for(notice, button) end if
        end if
        nil::std::threading::sleep_ms(5)
        tick = tick + 1
    end while
    return false
end fn

fn exercise(host: Window) -> i32
    let menu = create_menu(host, "Workspace").unwrap()
    let previous = create_menu_item(menu, "Previous", "Ctrl+Left").unwrap()
    let following = create_menu_item(menu, "Next", "Ctrl+Right").unwrap()
    let leave = create_menu_item(menu, "Leave", "Escape").unwrap()
    let root = window_root(host)
    let area = create_free_area(root).unwrap()
    if not set_expansion(area, true, true).unwrap() then return 10 end if
    let first = create_column(area).unwrap()
    let entry = create_entry(first, "retained").unwrap()
    let first_button = create_button(first, "first").unwrap()
    let second = create_column(area).unwrap()
    let second_button = create_button(second, "second").unwrap()
    if not set_expansion(first_button, true, true).unwrap() then return 11 end if
    if not set_expansion(second_button, true, true).unwrap() then return 12 end if

    if raise_widget(first).is_ok() then return 13 end if
    if place_widget(area, entry, 0, 0, 80, 80).is_ok() then return 14 end if
    if place_widget(root, first, 0, 0, 80, 80).is_ok() then return 15 end if
    if place_widget(area, first, 0, 0, 0, 80).is_ok() then return 16 end if
    if place_widget(area, first, 0, 0, 80, 65536).is_ok() then return 17 end if
    if not place_widget(area, first, 16, 12, 300, 180).unwrap() then return 18 end if
    if not show_window(host).unwrap() then return 19 end if
    if not wait_size(host, first, 300, 180) then return 20 end if
    if widget_visible(second).unwrap() then return 21 end if
    if not focus_widget(entry).unwrap() then return 22 end if
    if not widget_focused(entry).unwrap() then return 23 end if

    # Move and resize in place. Rejecting a later zero height must leave the
    # new allocation and the focused descendant intact.
    if not place_widget(area, first, -8, -4, 400, 260).unwrap() then return 24 end if
    if not wait_size(host, first, 400, 260) then return 25 end if
    if place_widget(area, first, 0, 0, 80, 0).is_ok() then return 26 end if
    if not place_widget(area, second, 20, 20, 360, 220).unwrap() then return 27 end if
    if not wait_size(host, second, 360, 220) or not widget_visible(second).unwrap() then return 28 end if
    if widget_width(first).unwrap() != 400 or widget_height(first).unwrap() != 260 then return 29 end if
    if not widget_focused(entry).unwrap() then return 30 end if
    if not raise_widget(first).unwrap() then return 31 end if
    if poll_event(host).is_error() or not widget_focused(entry).unwrap() then return 32 end if
    if not widget_focused(first).unwrap() or widget_text(entry).unwrap() != "retained" then return 33 end if
    if not expect_click(host, first_button, "first") then return 34 end if

    if not focus_widget(entry).unwrap() then return 35 end if
    if not raise_widget(second).unwrap() then return 36 end if
    if poll_event(host).is_error() or not widget_focused(entry).unwrap() then return 37 end if
    if not expect_click(host, second_button, "second") then return 38 end if
    if not expect_click(host, previous, "Left") then return 42 end if
    if not expect_click(host, following, "Right") then return 43 end if
    if not expect_click(host, leave, "Escape") then return 44 end if
    if not destroy_widget(second).unwrap() then return 39 end if
    if raise_widget(second).is_ok() or widget_visible(second_button).is_ok() then return 40 end if
    if not widget_visible(first).unwrap() then return 41 end if
    return 0
end fn

fn main() -> i32
    let host = create_window("NIL free area probe", 480, 320).unwrap()
    let status = exercise(host)
    if not close_window(host).unwrap() then return 1 end if
    if status != 0 then return status end if
    println("free-area-ok")
    return 0
end fn

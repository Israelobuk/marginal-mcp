//! Dependency-free Rust sorting candidate for Marginal's protocol-v1 C ABI.

use std::slice;
use std::str;
use std::sync::atomic::{AtomicBool, Ordering};

static STABLE: AtomicBool = AtomicBool::new(false);

fn skip_space(input: &[u8], cursor: &mut usize) {
    while *cursor < input.len() && matches!(input[*cursor], b' ' | b'\n' | b'\r' | b'\t') {
        *cursor += 1;
    }
}

fn parse_values(input: &[u8]) -> Option<Vec<i64>> {
    let mut cursor = 0;
    skip_space(input, &mut cursor);
    if input.get(cursor) != Some(&b'[') {
        return None;
    }
    cursor += 1;
    skip_space(input, &mut cursor);
    let mut values = Vec::new();
    if input.get(cursor) == Some(&b']') {
        cursor += 1;
        skip_space(input, &mut cursor);
        return (cursor == input.len()).then_some(values);
    }
    loop {
        skip_space(input, &mut cursor);
        let start = cursor;
        if input.get(cursor) == Some(&b'-') {
            cursor += 1;
        }
        let digits = cursor;
        while cursor < input.len() && input[cursor].is_ascii_digit() {
            cursor += 1;
        }
        if cursor == digits {
            return None;
        }
        if input[digits] == b'0' && cursor - digits > 1 {
            return None;
        }
        let token = str::from_utf8(&input[start..cursor]).ok()?;
        values.push(token.parse::<i64>().ok()?);
        skip_space(input, &mut cursor);
        match input.get(cursor) {
            Some(b',') => cursor += 1,
            Some(b']') => {
                cursor += 1;
                skip_space(input, &mut cursor);
                return (cursor == input.len()).then_some(values);
            }
            _ => return None,
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn marginal_setup(configuration: *const u8, length: usize) -> i32 {
    if configuration.is_null() || length == 0 {
        return 1;
    }
    let bytes = unsafe { slice::from_raw_parts(configuration, length) };
    match bytes {
        b"{\"stable\":true}" => STABLE.store(true, Ordering::Relaxed),
        b"{\"stable\":false}" | b"{}" => STABLE.store(false, Ordering::Relaxed),
        _ => return 1,
    }
    0
}

#[no_mangle]
pub unsafe extern "C" fn marginal_run(
    input: *const u8,
    input_length: usize,
    output: *mut u8,
    output_capacity: usize,
    output_length: *mut usize,
) -> i32 {
    if input.is_null() || output.is_null() || output_length.is_null() || input_length == 0 {
        return 1;
    }
    let input_bytes = unsafe { slice::from_raw_parts(input, input_length) };
    let Some(mut values) = parse_values(input_bytes) else {
        return 2;
    };
    if STABLE.load(Ordering::Relaxed) {
        values.sort();
    } else {
        values.sort_unstable();
    }
    let body = values
        .iter()
        .map(i64::to_string)
        .collect::<Vec<_>>()
        .join(",");
    let encoded = format!("[{body}]");
    let encoded = encoded.as_bytes();
    if encoded.len() > output_capacity {
        return 3;
    }
    unsafe {
        slice::from_raw_parts_mut(output, encoded.len()).copy_from_slice(encoded);
        *output_length = encoded.len();
    }
    0
}

#[no_mangle]
pub extern "C" fn marginal_teardown() -> i32 {
    0
}

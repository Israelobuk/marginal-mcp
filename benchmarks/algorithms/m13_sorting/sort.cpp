// C++20 equivalent using the same fixed protocol-v1 ABI and qsort algorithm.
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *skip_space(const char *cursor, const char *end) {
    while (cursor < end && (*cursor == ' ' || *cursor == '\n' ||
                            *cursor == '\r' || *cursor == '\t')) {
        ++cursor;
    }
    return cursor;
}

static int compare_int64(const void *left, const void *right) {
    int64_t a = *(const int64_t *)left;
    int64_t b = *(const int64_t *)right;
    return (a > b) - (a < b);
}

extern "C" int marginal_setup(const char *configuration_json, size_t configuration_length) {
    return configuration_json != NULL && configuration_length == 2 &&
                   configuration_json[0] == '{' && configuration_json[1] == '}'
               ? 0
               : 1;
}

extern "C" int marginal_run(const char *input_json, size_t input_length, char *output_json,
                 size_t output_capacity, size_t *output_length) {
    if (input_json == NULL || output_json == NULL || output_length == NULL ||
        input_length == 0 || input_length == SIZE_MAX) {
        return 1;
    }

    char *input = static_cast<char *>(malloc(input_length + 1));
    size_t max_count = input_length / 2 + 1;
    if (input == NULL || max_count > SIZE_MAX / sizeof(int64_t)) {
        free(input);
        return 2;
    }
    int64_t *values = static_cast<int64_t *>(malloc(max_count * sizeof(*values)));
    if (values == NULL) {
        free(input);
        return 2;
    }
    memcpy(input, input_json, input_length);
    input[input_length] = '\0';
    const char *cursor = input;
    const char *end = input + input_length;
    cursor = skip_space(cursor, end);
    if (cursor == end || *cursor++ != '[') {
        free(values);
        free(input);
        return 3;
    }
    cursor = skip_space(cursor, end);
    size_t count = 0;
    if (cursor < end && *cursor != ']') {
        for (;;) {
            cursor = skip_space(cursor, end);
            if (cursor == end || count == max_count) {
                free(values);
                free(input);
                return 3;
            }
            errno = 0;
            char *parsed_end = NULL;
            intmax_t parsed = strtoimax(cursor, &parsed_end, 10);
            if (errno == ERANGE || parsed_end == cursor || parsed_end > end ||
                parsed < INT64_MIN || parsed > INT64_MAX ||
                (parsed_end < end &&
                 (*parsed_end == '.' || *parsed_end == 'e' ||
                  *parsed_end == 'E' || *parsed_end == '+'))) {
                free(values);
                free(input);
                return 4;
            }
            values[count++] = (int64_t)parsed;
            cursor = skip_space(parsed_end, end);
            if (cursor == end) {
                free(values);
                free(input);
                return 3;
            }
            if (*cursor == ']') {
                break;
            }
            if (*cursor++ != ',') {
                free(values);
                free(input);
                return 3;
            }
        }
    } else if (cursor == end) {
        free(values);
        free(input);
        return 3;
    }
    if (*cursor++ != ']') {
        free(values);
        free(input);
        return 3;
    }
    cursor = skip_space(cursor, end);
    if (cursor != end) {
        free(values);
        free(input);
        return 3;
    }

    qsort(values, count, sizeof(*values), compare_int64);
    size_t offset = 0;
    if (output_capacity == 0) {
        free(values);
        free(input);
        return 5;
    }
    output_json[offset++] = '[';
    for (size_t index = 0; index < count; ++index) {
        int written = snprintf(output_json + offset, output_capacity - offset,
                              "%s%" PRId64, index == 0 ? "" : ",",
                              values[index]);
        if (written < 0 || (size_t)written >= output_capacity - offset) {
            free(values);
            free(input);
            return 5;
        }
        offset += (size_t)written;
    }
    if (offset >= output_capacity - 1) {
        free(values);
        free(input);
        return 5;
    }
    output_json[offset++] = ']';
    output_json[offset] = '\0';
    *output_length = offset;
    free(values);
    free(input);
    return 0;
}

extern "C" int marginal_teardown(void) { return 0; }

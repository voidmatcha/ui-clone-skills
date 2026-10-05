#!/usr/bin/env bash
# Presentation only: preserve verdict rows, bound per-frame terminal output.
# The caller retains the complete table in result.txt and the raw evidence.
ui_clone_print_result_excerpt() {
  awk '
    /^\| f-[[:digit:]]+ \|/ {
      frames++
      if (frames > 10) { omitted++; next }
    }
    { print }
    END {
      if (omitted) {
        printf "| frame-output | %d additional frame rows omitted from stdout; see result.txt | INFO |\n", omitted
      }
    }
  '
}

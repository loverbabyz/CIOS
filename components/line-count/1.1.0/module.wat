(module
  (memory (export "memory") 1 2)
  ;; Count LF, CR and CRLF separators. A trailing separator starts an empty line.
  (func (export "run") (param $size i32) (result i32)
    (local $i i32) (local $lines i32) (local $byte i32) (local $previous i32)
    (if (i32.eqz (local.get $size)) (then (return (i32.const 0))))
    (local.set $lines (i32.const 1))
    (loop $scan
      (local.set $byte (i32.load8_u (local.get $i)))
      (if (i32.or
            (i32.eq (local.get $byte) (i32.const 13))
            (i32.and (i32.eq (local.get $byte) (i32.const 10))
                     (i32.ne (local.get $previous) (i32.const 13))))
        (then (local.set $lines (i32.add (local.get $lines) (i32.const 1)))))
      (local.set $previous (local.get $byte))
      (local.set $i (i32.add (local.get $i) (i32.const 1)))
      (br_if $scan (i32.lt_u (local.get $i) (local.get $size))))
    (local.get $lines)))

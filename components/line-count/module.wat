(module
  (memory (export "memory") 1 2)
  ;; Count LF-delimited lines, including the final empty line after a trailing LF.
  (func (export "run") (param $size i32) (result i32)
    (local $i i32) (local $lines i32)
    (if (i32.eqz (local.get $size)) (then (return (i32.const 0))))
    (local.set $lines (i32.const 1))
    (loop $scan
      (if (i32.eq (i32.load8_u (local.get $i)) (i32.const 10))
        (then (local.set $lines (i32.add (local.get $lines) (i32.const 1)))))
      (local.set $i (i32.add (local.get $i) (i32.const 1)))
      (br_if $scan (i32.lt_u (local.get $i) (local.get $size))))
    (local.get $lines)))

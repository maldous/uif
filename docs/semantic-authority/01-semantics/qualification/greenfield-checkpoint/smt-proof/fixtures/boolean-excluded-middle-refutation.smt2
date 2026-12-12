(set-logic QF_UF)
(declare-const v0 Bool)
(assert (not (or v0 (not v0))))
(check-sat)

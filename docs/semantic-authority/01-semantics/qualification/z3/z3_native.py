import ctypes as C, ctypes.util

lib = C.CDLL(ctypes.util.find_library('z3') or 'libz3.so.4')
def bind(name, args, result):
    f = getattr(lib, 'Z3_' + name); f.argtypes = args; f.restype = result; return f
P, I, S = C.c_void_p, C.c_int, C.c_char_p
cfg = bind('mk_config', [], P)
ctx = bind('mk_context', [P], P)
delcfg = bind('del_config', [P], None)
delctx = bind('del_context', [P], None)
run = bind('eval_smtlib2_string', [P,S], S)
version = bind('get_full_version', [], S)().decode()
def query(script):
    conf = cfg(); context = ctx(conf); delcfg(conf)
    try: return run(context, script.encode()).decode()
    finally: delctx(context)
if __name__ == '__main__':
    print(version)
    print(query('(declare-const x Int) (assert (> x 0)) (check-sat) (get-model)'))
    print(query('(assert false) (check-sat)'))

"""Derive the typed review guard from the exact protected C guard source."""
import argparse
from hashlib import sha256
from pathlib import Path

PIN='c8eacfe9ddc9aab550bf7b733575c8dbd37cd7bba923e986a41737e696cf809b'
OLD='''        } else if (!S_ISREG(info.st_mode) || (flags & O_ACCMODE) != O_WRONLY ||
                   info.st_uid != UIF_UID || info.st_nlink != 1 || (info.st_mode & 0077)) {
            refuse();
        }
'''
NEW='''        } else if (((fd == 1 && !S_ISFIFO(info.st_mode)) ||
                    (fd == 2 && !S_ISREG(info.st_mode))) || (flags & O_ACCMODE) != O_WRONLY ||
                   (fd == 2 && (info.st_uid != UIF_UID || info.st_nlink != 1 || (info.st_mode & 0077))) ) {
            refuse();
        }
'''
OLD_ARGS='''    char *args[] = {UIF_NATIVE, "exec", "--json", "--ignore-user-config", "--sandbox", argv[1],
                    "-c", "approval_policy=\\"never\\"", "-c", "model_reasoning_effort=\\"medium\\"",
                    "--model", "gpt-6.1-sol", "--cd", argv[2], "--output-last-message", argv[3],
                    "-", NULL};
'''
NEW_ARGS='''    /* Typed-review controller speaks bounded App Server RPC on stdout FIFO.
     * Decision data never travels through final-message or stderr. */
    char *args[] = {UIF_NATIVE, "-c", "forced_login_method=\\"chatgpt\\"",
                    "app-server", "--stdio", NULL};
'''
OLD_WORKSPACE = '    size_t n = issue_length(attempt_name);\n'
NEW_WORKSPACE = '''    size_t n = issue_length(attempt_name);
    if (review && !strncmp(attempt_name, "ledger-", 7)) {
        size_t hex_length = strspn(attempt_name + 7, "0123456789abcdef");
        n = hex_length == 64 ? 71 : 0;
    }
'''


def transform(raw):
    if sha256(raw).hexdigest() != PIN:
        raise ValueError('unexpected guard source pin')
    text = raw.decode()
    if text.count(OLD) != 1 or text.count(OLD_ARGS) != 1 or text.count(OLD_WORKSPACE) != 1:
        raise ValueError('unexpected guard anchors')
    return text.replace(OLD, NEW).replace(OLD_ARGS, NEW_ARGS).replace(OLD_WORKSPACE, NEW_WORKSPACE).encode()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    out = transform(args.input.read_bytes())
    with args.output.open('xb') as stream:
        stream.write(out)
    print(sha256(out).hexdigest())


if __name__ == '__main__':
    main()

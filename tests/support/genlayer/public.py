"""Method decorators. They only tag the function in this harness."""


class _Write:
    def __call__(self, fn):
        fn._gl_kind = "write"
        return fn

    @property
    def payable(self):
        def decorate(fn):
            fn._gl_kind = "write_payable"
            return fn

        return decorate


write = _Write()


def view(fn):
    fn._gl_kind = "view"
    return fn


def private(fn):
    fn._gl_kind = "private"
    return fn

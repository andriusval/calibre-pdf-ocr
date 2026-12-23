# The ONNX Runtime library of calibre through its C interface, because calibre has the library but not its Python module.

import ctypes
import struct
from ctypes import POINTER, byref, c_char_p, c_int, c_int64, c_size_t, c_void_p

# The places of the functions in OrtApi; the library keeps the order in all versions.
PLACES = {
    'GetErrorMessage': 2, 'CreateEnv': 3, 'CreateSessionFromArray': 8, 'Run': 9, 'CreateSessionOptions': 10, 'SetIntraOpNumThreads': 24,
    'SessionGetInputName': 36, 'SessionGetOutputName': 37, 'CreateTensorWithDataAsOrtValue': 49, 'GetTensorMutableData': 51,
    'GetDimensionsCount': 61, 'GetDimensions': 62, 'GetTensorTypeAndShape': 65, 'CreateCpuMemoryInfo': 69, 'AllocatorFree': 76,
    'GetAllocatorWithDefaultOptions': 78, 'ReleaseEnv': 92, 'ReleaseStatus': 93, 'ReleaseMemoryInfo': 94, 'ReleaseSession': 95, 'ReleaseValue': 96,
    'ReleaseTensorTypeAndShapeInfo': 99, 'ReleaseSessionOptions': 100,
}
# The version of the interface that has these functions, and older than the library of calibre 9.0.
API_VERSION = 17
LOG_ERRORS = 3
FLOAT = 1
SIZES = {'f': 4, 'q': 8}


class ApiBase(ctypes.Structure):
    _fields_ = [('GetApi', ctypes.CFUNCTYPE(c_void_p, ctypes.c_uint32)), ('GetVersionString', ctypes.CFUNCTYPE(c_char_p))]


class Runtime:
    def __init__(self, path):
        # close() must also work when a step below fails.
        self.sessions, self.env, self.memory = [], None, None
        library = ctypes.CDLL(path)
        library.OrtGetApiBase.restype = POINTER(ApiBase)
        base = library.OrtGetApiBase().contents
        self.version = base.GetVersionString().decode('ascii', 'replace')
        table = base.GetApi(API_VERSION)
        # A call through an empty table stops calibre, so an unknown library must fail here.
        if not table:
            raise RuntimeError(f'ONNX Runtime {self.version} does not have the interface version {API_VERSION}')
        self.table = ctypes.cast(table, POINTER(c_void_p))
        self.env, self.memory, self.allocator = c_void_p(), c_void_p(), c_void_p()
        self._call('CreateEnv', c_int(LOG_ERRORS), c_char_p(b'pdf_ocr'), byref(self.env))
        self._call('CreateCpuMemoryInfo', c_int(1), c_int(0), byref(self.memory))
        self._call('GetAllocatorWithDefaultOptions', byref(self.allocator))

    def _function(self, name, result, args):
        return ctypes.CFUNCTYPE(result, *(c_void_p if type(a).__name__ == 'CArgObject' else type(a) for a in args))(self.table[PLACES[name]])

    def _call(self, name, *args):
        status = self._function(name, c_void_p, args)(*args)
        if status:
            status = c_void_p(status)
            text = self._function('GetErrorMessage', c_char_p, [status])(status)
            self._free('ReleaseStatus', status)
            raise RuntimeError(f'ONNX Runtime {name}: {(text or b"").decode("utf-8", "replace")}')

    def _free(self, name, pointer):
        if pointer:
            self._function(name, None, [pointer])(pointer)

    def __del__(self):
        # The language search and the text checks keep only a read function, so the memory goes when they drop it.
        if ctypes is not None:
            self.close()

    def close(self):
        for session, _, _ in self.sessions:
            self._free('ReleaseSession', session)
        self.sessions = []
        self._free('ReleaseMemoryInfo', self.memory)
        self._free('ReleaseEnv', self.env)
        self.memory = self.env = None

    def load(self, model, threads=1):
        options, session = c_void_p(), c_void_p()
        self._call('CreateSessionOptions', byref(options))
        try:
            self._call('SetIntraOpNumThreads', options, c_int(threads))
            # The model comes as bytes, because a path has another character type on Windows.
            self._call('CreateSessionFromArray', self.env, c_char_p(model), c_size_t(len(model)), options, byref(session))
        finally:
            self._free('ReleaseSessionOptions', options)
        self.sessions.append((session, self._name('SessionGetInputName', session, 0), self._name('SessionGetOutputName', session, 0)))
        return self.sessions[-1]

    def _name(self, function, session, number):
        name = c_void_p()
        self._call(function, session, c_size_t(number), self.allocator, byref(name))
        try:
            return ctypes.string_at(name)
        finally:
            self._call('AllocatorFree', self.allocator, name)

    def _shape(self, value):
        info, count = c_void_p(), c_size_t()
        self._call('GetTensorTypeAndShape', value, byref(info))
        try:
            self._call('GetDimensionsCount', info, byref(count))
            sizes = (c_int64 * count.value)()
            self._call('GetDimensions', info, ctypes.cast(sizes, c_void_p), count)
        finally:
            self._free('ReleaseTensorTypeAndShapeInfo', info)
        return tuple(sizes)

    def _step(self, session, value, names):
        handle, name, _ = session
        out = (c_void_p * len(names))()
        self._call('Run', handle, c_void_p(), ctypes.cast((c_char_p * 1)(name), c_void_p), ctypes.cast((c_void_p * 1)(value.value), c_void_p), c_size_t(1),
                   ctypes.cast((c_char_p * len(names))(*names), c_void_p), c_size_t(len(names)), ctypes.cast(out, c_void_p))
        return [c_void_p(v) for v in out]

    def _data(self, value, kind):
        place, count = c_void_p(), 1
        for size in self._shape(value):
            count *= size
        self._call('GetTensorMutableData', value, byref(place))
        return ctypes.string_at(place, count * SIZES[kind])

    def run(self, session, data, shape, best=None):
        # Returns the shape of the model output, and its bytes or, with the best session, the bytes of the largest values and of their places.
        sizes = (c_int64 * len(shape))(*shape)
        value, values = c_void_p(), []
        expected = SIZES['f']
        for size in shape:
            expected *= size
        # The library reads the memory without a check of its length.
        if len(data) != expected:
            raise ValueError(f'{len(data)} bytes for the shape {shape}')
        self._call('CreateTensorWithDataAsOrtValue', self.memory, c_char_p(data), c_size_t(len(data)), ctypes.cast(sizes, c_void_p),
                   c_size_t(len(shape)), c_int(FLOAT), byref(value))
        values.append(value)
        try:
            values += self._step(session, value, [session[2]])
            out = values[1]
            if best is None:
                return self._shape(out), self._data(out, 'f')
            values += self._step(best, out, [b'v', b'i'])
            return self._shape(out), self._data(values[2], 'f'), self._data(values[3], 'q')
        finally:
            for v in values:
                self._free('ReleaseValue', v)


def _varint(n):
    out = b''
    while n > 127:
        out, n = out + bytes([n & 127 | 128]), n >> 7
    return out + bytes([n])


def _field(number, value):
    if isinstance(value, int):
        return _varint(number << 3) + _varint(value)
    return _varint(number << 3 | 2) + _varint(len(value)) + value


def best_model():
    # A model with one TopK node finds the best character of each step, because Python is slow for thousands of characters.
    def tensor(name, kind, last):
        shape = b''.join(_field(1, _field(2, size)) for size in (b'n', b't', last))
        return _field(1, name) + _field(2, _field(1, _field(1, kind) + _field(2, shape)))
    one = _field(1, 1) + _field(2, 7) + _field(8, b'k') + _field(9, struct.pack('<q', 1))
    node = _field(1, b'x') + _field(1, b'k') + _field(2, b'v') + _field(2, b'i') + _field(4, b'TopK')
    graph = (_field(1, node) + _field(2, b'best') + _field(5, one) + _field(11, tensor(b'x', FLOAT, b'c'))
             + _field(12, tensor(b'v', FLOAT, b'k')) + _field(12, tensor(b'i', 7, b'k')))
    return _field(1, 8) + _field(7, graph) + _field(8, _field(1, b'') + _field(2, 13))

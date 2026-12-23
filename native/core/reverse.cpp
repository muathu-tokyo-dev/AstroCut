// CPython limited API. The window borrows Python owners for this call only.
// Keep PyAV's frame metadata and scaling rules, including chroma positioning.
#define Py_LIMITED_API 0x030b0000
#include <Python.h>
#include <climits>
#include <memory>

namespace {
struct Drop { void operator()(PyObject* p) const noexcept { Py_DECREF(p); } };
using Ref = std::unique_ptr<PyObject, Drop>;

PyObject* fill(PyObject*, PyObject* args) {
    PyObject *decoder, *converter, *cancelled, *publish;
    int first, last, stride, width;
    if (!PyArg_ParseTuple(args, "OOOOiiii", &decoder, &converter, &cancelled,
                          &publish, &first, &last, &stride, &width)) return nullptr;
    if (!PyIter_Check(decoder)) {
        PyErr_SetString(PyExc_TypeError, "Expected a frame iterator");
        return nullptr;
    }
    if (stride <= 0 || first < 0 || width <= 0 || last == INT_MAX) {
        PyErr_SetString(PyExc_ValueError, "Invalid reverse window");
        return nullptr;
    }
    for (int k = first; k <= last; ++k) {
        Ref stop(PyObject_CallNoArgs(cancelled));
        if (!stop) return nullptr;
        int done = PyObject_IsTrue(stop.get());
        if (done < 0) return nullptr;
        if (done) Py_RETURN_NONE;
        if (k % stride) continue;
        Ref frame(PyIter_Next(decoder));
        if (!frame) {
            if (!PyErr_Occurred()) PyErr_SetString(PyExc_EOFError, "Incomplete reverse window");
            return nullptr;
        }
        Ref packed(PyObject_CallFunction(converter, "Oi", frame.get(), width));
        if (!packed) return nullptr;
        Ref ok(PyObject_CallFunction(publish, "iO", k, packed.get()));
        if (!ok) return nullptr;
        if (ok.get() == Py_False) break;
    }
    Py_RETURN_NONE;
}

PyMethodDef methods[] = {
    {"fill", fill, METH_VARARGS, "Decode one cancellable reverse window."},
    {nullptr, nullptr, 0, nullptr}
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_ac_reverse", nullptr, -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}
PyMODINIT_FUNC PyInit__ac_reverse() { return PyModule_Create(&module); }

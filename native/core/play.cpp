// Time queries on the current PlaybackIndex snapshot. No references retained.
#define Py_LIMITED_API 0x030b0000
#include <Python.h>
#include <cstring>
#include <cmath>

namespace {
// A row query uses the same subtraction as the renderer, including its
// rounding at a cut. Preroll compares against the future horizon instead.
PyObject* window(PyObject*, PyObject* args) {
    PyObject *clips, *bounds, *active;
    double now, until, margin;
    int render;
    if (!PyArg_ParseTuple(args, "OOdddpO", &clips, &bounds, &now, &until,
                          &margin, &render, &active)) return nullptr;
    if (!PyTuple_Check(clips) || !PyBytes_Check(bounds) || !PyTuple_Check(active)) {
        PyErr_SetString(PyExc_TypeError, "Expected a playback snapshot");
        return nullptr;
    }
    const Py_ssize_t count = PyTuple_Size(clips);
    constexpr Py_ssize_t step = 2*sizeof(double);
    if (PyBytes_Size(bounds) % step || PyBytes_Size(bounds)/step != count) {
        PyErr_SetString(PyExc_ValueError, "Unexpected playback snapshot size");
        return nullptr;
    }
    const char* data = PyBytes_AsString(bounds);
    PyObject* result = PyList_New(0);
    if (!result) return nullptr;
    const auto n = PyTuple_Size(active);
    Py_ssize_t pos = 0, keep = -1;
    for (Py_ssize_t i=0; i<count; ++i) {
        if (keep < i && pos < n) {
            keep = PyLong_AsSsize_t(PyTuple_GetItem(active, pos++));
            if (PyErr_Occurred()) {
                Py_DECREF(result);
                return nullptr;
            }
        }
        double span[2];
        std::memcpy(span, data+i*step, step);
        bool later = render ? now < span[0]-margin : span[0] > until+margin;
        if (keep != i && (later || span[1]+margin <= now)) continue;
        if (PyList_Append(result, PyTuple_GetItem(clips, i)) < 0) {
            Py_DECREF(result);
            return nullptr;
        }
    }
    return result;
}
// Called under StreamReader.cond. The producer publishes strictly increasing
// indices. On any miss leave the whole queue to the waiting/restart path.
PyObject* take(PyObject*, PyObject* args) {
    PyObject *queue, *pop;
    double t, t0, rate;
    int stride;
    long long last;
    if (!PyArg_ParseTuple(args, "OOdddiL", &queue, &pop, &t, &t0, &rate, &stride, &last))
        return nullptr;
    double target = std::floor((t-t0)*rate+1e-6);
    if (!(target >= 0 && target < 0x1p53) || stride <= 0) Py_RETURN_NONE;
    auto k = static_cast<long long>(target);
    k -= k % stride;
    if (k <= last) Py_RETURN_NONE;
    Py_ssize_t count = PySequence_Size(queue);
    if (count < 0) return nullptr;
    for (Py_ssize_t i=0; i<count; ++i) {
        PyObject* item = PySequence_GetItem(queue, i);
        if (!item) return nullptr;
        PyObject* index = PyTuple_GetItem(item, 0);
        auto value = index ? PyLong_AsLongLong(index) : -1;
        Py_DECREF(item);
        if (PyErr_Occurred()) return nullptr;
        if (value > k) Py_RETURN_NONE;
        if (value != k) continue;
        for (Py_ssize_t j=0; j<i; ++j) {
            PyObject* stale = PyObject_CallNoArgs(pop);
            if (!stale) return nullptr;
            Py_DECREF(stale);
        }
        return PyObject_CallNoArgs(pop);
    }
    Py_RETURN_NONE;
}

PyMethodDef methods[] = {
    {"take", take, METH_VARARGS, "Consume through the exact requested picture, or leave the queue intact."},
    {"window", window, METH_VARARGS, "Select visible clips or decoder candidates in stable order."},
    {nullptr, nullptr, 0, nullptr}
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_ac_play", nullptr, -1,
                      methods, nullptr, nullptr, nullptr, nullptr};
}
PyMODINIT_FUNC PyInit__ac_play() { return PyModule_Create(&module); }

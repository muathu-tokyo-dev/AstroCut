#pragma once
#include <cstdint>
#include <cstddef>
#define AC_API extern "C" __declspec(dllexport)
using Byte = std::uint8_t;
static_assert(sizeof(void*) == 8);

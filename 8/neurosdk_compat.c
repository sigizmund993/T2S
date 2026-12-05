// Прокладка совместимости для libneurosdk2.so 1.0.6.39 (BrainBit, сборка ubuntu24_04) на Ubuntu 22.04.
// Только в этой сборке есть HeadBand, но она собрана под 24.04: glibc 2.38, GLib 2.80, libc++ 18.
// В 22.04 — glibc 2.35, GLib 2.72, libc++abi 14. Недостающие функции даём здесь; patch_neurosdk.py
// снимает с .so требования GLIBC_2.36/2.38, чтобы эти символы искались без версии и находились тут.
// Загружать с RTLD_GLOBAL до libneurosdk2.so (это делает headband_linux.py).
// Сборка (это делает setup_neurosdk_linux.sh):
//   gcc -shared -fPIC -O2 -o neurosdk_linux/libneurosdk_compat.so neurosdk_compat.c $(pkg-config --cflags --libs glib-2.0) -l:libc++abi.so.1
#define _GNU_SOURCE
#include <errno.h>
#include <glib.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/random.h>
#include <unwind.h>

// ---------- glibc 2.36 / 2.38 ----------
// __isoc23_* отличаются от обычных только разбором 0b-префикса (C23) — для SDK не важно.

int __isoc23_sscanf(const char *s, const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    int r = vsscanf(s, fmt, ap);
    va_end(ap);
    return r;
}

long __isoc23_strtol(const char *s, char **end, int base) { return strtol(s, end, base); }

unsigned long __isoc23_strtoul(const char *s, char **end, int base) { return strtoul(s, end, base); }

uint32_t arc4random(void) {
    uint32_t v;
    while (getrandom(&v, sizeof v, 0) != (ssize_t)sizeof v)
        if (errno != EINTR) abort();
    return v;
}
// fmod@GLIBC_2.38 — та же fmod; после снятия версии берётся fmod из libm 22.04.

// ---------- GLib 2.80 ----------

gboolean g_once_init_enter_pointer(void *location) { return (g_once_init_enter)(location); }

void g_once_init_leave_pointer(void *location, gpointer result) { (g_once_init_leave)(location, (gsize)result); }

// ---------- libc++abi 18 ----------
// __cxa_init_primary_exception (нужна std::make_exception_ptr из libc++ 18). Реализация как в
// libc++abi 18 cxa_exception.cpp; раскладка __cxa_exception на x86_64 у 14 и 18 одинаковая (128 байт).

typedef void (*handler_t)(void);

struct cxa_exception {          // libc++abi, __LP64__
    void *reserve;
    size_t referenceCount;
    void *exceptionType;        // std::type_info*
    void (*exceptionDestructor)(void *);
    handler_t unexpectedHandler;
    handler_t terminateHandler;
    struct cxa_exception *nextException;
    int handlerCount;
    int handlerSwitchValue;
    const unsigned char *actionRecord;
    const unsigned char *languageSpecificData;
    void *catchTemp;
    void *adjustedPtr;
    struct _Unwind_Exception unwindHeader;
};
_Static_assert(sizeof(struct cxa_exception) == 128, "layout __cxa_exception");

handler_t _ZSt13get_terminatev(void);   // std::get_terminate()  из libc++abi
handler_t _ZSt14get_unexpectedv(void);  // std::get_unexpected() из libc++abi
void __cxa_decrement_exception_refcount(void *thrown_object);

static const uint64_t kOurExceptionClass = 0x434C4E47432B2B00ULL;  // "CLNGC++\0"

static void exception_cleanup_func(_Unwind_Reason_Code reason, struct _Unwind_Exception *ue) {
    if (reason != _URC_FOREIGN_EXCEPTION_CAUGHT)
        abort();
    __cxa_decrement_exception_refcount(ue + 1);
}

struct cxa_exception *__cxa_init_primary_exception(void *object, void *tinfo, void (*dest)(void *)) {
    struct cxa_exception *h = (struct cxa_exception *)object - 1;
    h->referenceCount = 0;
    h->unexpectedHandler = _ZSt14get_unexpectedv();
    h->terminateHandler = _ZSt13get_terminatev();
    h->exceptionType = tinfo;
    h->exceptionDestructor = dest;
    h->unwindHeader.exception_class = kOurExceptionClass;
    h->unwindHeader.exception_cleanup = exception_cleanup_func;
    return h;
}

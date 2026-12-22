/* SPDX-License-Identifier: GPL-2.0-or-later
 * Syntax-only ARM layout comparison. No camera platform, linking or stubs.
 * Supply the two dependencies of tasks.h without importing a DryOS platform. */
#include <stddef.h>
#include <stdint.h>
#define _dryos_h_
typedef void (*thunk)(void);
#define SIZE_CHECK_STRUCT(t, n) _Static_assert(sizeof(struct t) == (n), #t)
#include "tasks.h"

#define FIELD(t, f, offset) _Static_assert(offsetof(struct t, f) == (offset), #f)
SIZE_CHECK_STRUCT(task, 0x54);
FIELD(task, entry, 0x0c);
FIELD(task, arg, 0x10);
FIELD(task, waitObjId, 0x14);
FIELD(task, stackStartAddr, 0x1c);
FIELD(task, stackSize, 0x20);
FIELD(task, name, 0x24);
FIELD(task, self, 0x30);
FIELD(task, taskId, 0x40);
FIELD(task, currentState, 0x49);
FIELD(task, sleepReason, 0x4d);
FIELD(task, context, 0x50);
SIZE_CHECK_STRUCT(context, 0x40);
FIELD(context, cpsr, 0);
FIELD(context, pc, 0x3c);

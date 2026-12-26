// SJE overrides for functions I couldn't find stubs for,
// as well as ones that I think function sig has changed,
// so we can define wrappers.
//
// EOS 2000D 1.1.0 experimental build:
// ASSUMPTION: the 2000D.130 wrapper shape also applies to 1.1.0.
// The low half of task_id indexes the task array (stride 0x54), and
// _get_task_info_by_id takes the full taskId. Confirm on hardware.

#include <tasks.h>

extern int _get_task_info_by_id(int, void*);

#ifndef CONFIG_INSTALLER
extern struct task* first_task;
int get_task_info_by_id(int unknown_flag, int task_id, void *task_attr)
{
    struct task *task = first_task + (task_id & 0xffff);
    return _get_task_info_by_id(task->taskId, task_attr);
}
#endif

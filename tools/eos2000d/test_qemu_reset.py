"""Small synthetic fixtures for the optional 110 emulator experiments."""
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from . import qemu_reset_report as report
from .qemu_probe import compare_window, resource_list


class EvidenceTests(unittest.TestCase):
    def test_control_register_transitions(self):
        rows = [dict(pc="reset"), dict(pc="setup")]
        rows += [dict(pc=f"0x{pc:08X}", registers=f"R00={r:08x} R01=ffffdfff")
                 for pc, r in report.CONTROL_STOPS]
        self.assertEqual(len(report.check_controls(rows)), 9)
        for i in range(2, len(rows)):
            for altered in ([], [rows[i]] * 2, [dict(rows[i], registers="R00=00000000")]):
                with self.subTest(i=i), self.assertRaises(ValueError):
                    report.check_controls(rows[:i] + altered + rows[i+1:])
        for i, bad in ((4, "R00=c000307d"), (8, "R00=c005307c R01=ffffffff"),
                       (4, "R00=c000307c R00=c000307d")):
            with self.assertRaises(ValueError):
                report.check_controls(rows[:i] + [dict(rows[i], registers=bad)] + rows[i+1:])

    def test_full_window(self):
        data = bytes(range(256)) * 5
        base = (1 << 32) - len(data)
        debugger = Mock()
        debugger.memory.side_effect = lambda a, n: data[a-base:a-base+n]
        actual = compare_window(debugger, b'abc' + data, base, 3, len(data))
        self.assertEqual(actual['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(debugger.memory.call_count, 2)
        for offset, size in ((-1, 1), (0, len(data)+1), (0, 0), (4, len(data))):
            with self.assertRaises(ValueError):
                compare_window(debugger, data, base, offset, size)
        debugger.memory.side_effect = lambda a, n: data[a-base:a-base+n-1]
        with self.assertRaises(ValueError):
            compare_window(debugger, data, base, 0, len(data))

    def test_bounded_resource_walk(self):
        def walk(first, end):
            debugger = Mock()
            debugger.memory.side_effect = [struct.pack('<I', first),
                struct.pack('<7I', 0, end, 0, 0x52000000, 0x4000, 0, 5)]
            return resource_list(debugger, 0x3000)
        self.assertEqual(walk(0x4000, 0x3000), [[0x52000000, 0x4000, 5]])
        self.assertEqual(walk(0x3000, 0), [])
        for addr in (0, 0x4000, 0x3001, 0xfffffff0):
            with self.assertRaises(ValueError):
                walk(0x4000, addr)

    def test_handshake_requires_every_step(self):
        def dispatch(address):
            return dict(pc='0xFE0D3D1C', current=dict(name='Startup'), registers=[address])
        def state(mask):
            return ('00'*28 + struct.pack('<II', 1, mask).hex())
        events = [
            dispatch('0x0003110C'),
            dict(operation='intercom-configured', pc='0xFE10C1DC',
                 callback_state='00'*8 + struct.pack('<II', 0xFE0C3A10, 2).hex()),
            dict(operation='intercom-send', pc='0xFE298564', lr='0xFE10FC80', payload='04020000'),
            dict(operation='irq-reason', irq=80),
            dict(operation='irq-handler', irq=80, handler='0xFE298370'),
            dict(operation='irq-reason', irq=54),
            dict(operation='irq-handler', irq=54, handler='0xFE2983F4'),
            dict(pc='0xFE0C3A10', lr='0xFE10BFD8', registers=['0x00000002']),
            dict(operation='sequence-notify', sequencer=state(0x20000002), registers=['', '0x00000002']),
            dict(operation='sequence-mask-updated', sequencer=state(0x20000000)),
            dict(operation='sequence-mask-updated', sequencer=state(0)),
            dispatch('0x00031118'),
            dict(operation='entry', current=dict(name='FileMgr')),
            dispatch('0x00031124'),
            dict(operation='entry', current=dict(name='RscMgr')),
        ]
        events = [dict({'operation': 'other', 'pc': ''}, **e) for e in events]
        report.check_handshake(events)
        for i in range(len(events)):
            with self.subTest(omit=i), self.assertRaises(ValueError):
                report.check_handshake(events[:i] + events[i+1:])
        events[9], events[10] = events[10], events[9]
        with self.assertRaises(ValueError):
            report.check_handshake(events)

    def test_serial_exchange(self):
        def row(address, op, value, pc=''):
            return dict(module='SIO3', address=address, operation=op, value=value, pc=pc)
        rows = [row('0xC022D0C4', 'write', 0x93D800, '0x0010297C'),
                row('0xC022D0C4', 'write', 0x83DC00, '0xFE121EC8')]
        rows += [row('0xC0820318', 'write', v) for v in (0x604, 0x200, 0)]
        rows += [row('0xC082031C', 'read', v) for v in (0x2C2A, 0x2C2A, 0x200, 0x200)]
        report.check_wire(rows)
        for invalid in (rows[1:], rows[:-1], rows[:2]+rows[5:]+rows[2:5]):
            with self.assertRaises(ValueError):
                report.check_wire(invalid)

    def test_progress_requires_post_controller_tick_and_no_failure(self):
        events = [dict(operation='entry', current=dict(name='ShootCapture')),
                  dict(operation='irq-handler', irq=100, handler='0xFE29F18C'),
                  dict(operation='entry', current=dict(name='MainCtrl')),
                  dict(operation='irq-reason', irq=9)]
        good = dict(bounded_stop=True)
        report.check_progress(good, events)
        for bad in ({}, dict(good, error='timeout'), dict(good, assertion={}),
                    dict(good, stop_address='0x00003CBC'), dict(bounded_stop=1)):
            with self.assertRaises(ValueError):
                report.check_progress(bad, events)
        with self.assertRaises(ValueError):
            report.check_progress(good, events[-1:] + events[:-1])

    def test_stack_reuse_requires_return_and_switch(self):
        def created(pointer):
            return dict(operation="created-tcb", current=dict(pointer="0x00"),
                        created=dict(pointer=pointer, stack_base="0x100000", stack_size=256,
                                     saved_sp="0x1000C0", entry="0x4000", argument="0x0",
                                     name_pointer="0x8000"),
                        creation_descriptor=struct.pack("<6I", 0, 0x4000, 0, 0, 256, 0x8000).hex())
        first, second = created("0x100"), created("0x200")
        old = dict(pointer="0x100")
        ret = dict(current=old, operation="context", pc="0x00004200")
        switch = dict(current=old, operation="switch", pc="0x00001D28")
        self.assertEqual(report.check_stacks([first, ret, switch, second]), 2)
        for invalid in ([first, switch, second], [first, ret, second],
                        [first, ret, switch, second, ret]):
            with self.assertRaises(ValueError):
                report.check_stacks(invalid)

    def test_startup_return_requires_all_queues_and_a_later_timer(self):
        startup = dict(name="Startup")
        events = [dict(current=startup, operation="dispatch", pc="0xFE0D3D1C",
                       registers=[f"0x{x:08X}"]) for x in
                  (0x3110C, 0x31118, 0x31124, 0x31130, 0x3113C, 0x31148)]
        events.extend(dict(current=dict(name=name), operation="message-receive",
                           pc="0x000075D0", lr=lr) for name, lr in
                      (("GuiMainTask", "0xFE0CC520"), ("ImgPlayDrv", "0xFE27D9DC"),
                       ("DisplayMgr", "0xFE2C13F0")))
        events.extend([dict(current=startup, operation="debug-call", pc="0xFE11F3C8",
                            lr="0xFE0D3D88", registers=["0x00000000", "0x00000005", "0xFE0D3EFC"]),
                       dict(current=startup, operation="context", pc="0x00004200", lr="0xFE0D3D98"),
                       dict(current=startup, operation="switch", pc="0x00001D28"),
                       dict(current=dict(name="PowerMgr"), operation="irq-reason", irq=9)])
        report.check_startup_return(events)
        for i in range(len(events)):
            with self.subTest(omit=i), self.assertRaises(ValueError):
                report.check_startup_return(events[:i] + events[i+1:])

    def test_independent_runs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for i in (1, 2):
                folder = root / f'reset-window-{i}'
                folder.mkdir()
                (folder/'result.json').write_text('{}')
                (folder/'flashif.jsonl').write_text('{"time_monotonic_ns": 1}')
            with self.assertRaisesRegex(ValueError, 'same flash trace'):
                report.check_pair(root)
            (folder/'flashif.jsonl').write_text('{"time_monotonic_ns": 2}')
            with patch.object(report, 'check_run', side_effect=[
                    dict(machine='a', outcome='ok'), dict(machine='a', outcome='failed')]):
                with self.assertRaisesRegex(ValueError, 'disagree'):
                    report.check_pair(root)


class ModelTests(unittest.TestCase):
    def test_gates_and_jp51_state(self):
        source = r"""
#include <assert.h>
#include "eos2000d_flashif.h"
#include "eos2000d_jp51.h"
#include "eos2000d_display.h"
int main(void) {
    EosFlashIF f;
    assert(eos_fi_select(&f, "2000D", "110;reset-window=rom1")==0 && !f.enabled);
    assert(eos_fi_select(&f, "2000D", EOS_110_RAM)==1 && f.enabled);
    assert(!eos_jp51_selected(EOS_110_RAM));
    assert(eos_jp51_selected(EOS_110_RAM ";jp51=init"));
    assert(eos_fi_select(&f, "1300D", EOS_110_RAM)<0 && !f.enabled);
    const char *bad[] = {"130;reset-window=rom1", "110;ram-layout=512m",
        "110;reset-window=rom1;start=main", "110;reset-window=rom1;vectors=low",
        "110;reset-window=rom1;ram-layout=512m", "110;jp51=init",
        EOS_110_RAM ";jp51=init;jp51=init", EOS_110_RAM ";jp51=unknown"};
    for (unsigned i=0; i<sizeof(bad)/sizeof(*bad); i++)
        assert(eos_fi_select(&f,"2000D",bad[i])<0 && !f.enabled);
    assert(eos_display_selected(EOS_110_RAM ";jp51=init;display=control"));
    assert(!eos_display_selected(EOS_110_RAM ";jp51=init"));
    assert(eos_fi_select(&f,"2000D", EOS_110_RAM ";display=control")<0);
    assert(!eos_ml_lab_selected(NULL) && !eos_ml_lab_selected(EOS_110_DISPLAY));
    assert(eos_ml_lab_selected(EOS_110_DISPLAY ";ml-lab=1"));
    assert(eos_fi_select(&f,"2000D",EOS_110_DISPLAY ";ml-lab=1")==1);
    assert(eos_fi_select(&f,"1300D",EOS_110_DISPLAY ";ml-lab=1")<0);
    assert(eos_fi_select(&f,"2000D","130;ml-lab=1")<0);
    assert(eos_fi_select(&f,"2000D","110;ml-lab=1")<0);
    assert(eos_fi_select(&f,"2000D",EOS_110_RAM ";ml-lab=1")<0);
    assert(eos_fi_select(&f,"2000D",EOS_110_DISPLAY ";ml-lab=1;ml-lab=1")<0);
    assert(eos_fi_select(&f,"2000D",EOS_110_DISPLAY ";ml-lab=0")<0);
    EosDisplayControl d = {0};
    uint32_t v = 3;
    assert(!eos_display_access(&d,0xc04000b4,true,&v));
    d.enabled = true;
    assert(eos_display_access(&d,0xc04000b4,true,&v));
    v = 0;
    assert(eos_display_access(&d,0xc04000b4,false,&v) && v==3);
    assert(!eos_display_access(&d,0xc04000a4,false,&v));
    eos_display_access(&d,0xc04000c4,true,&v);
    eos_display_access(&d,0xc04000c0,true,&v);
    v = 15;
    eos_display_access(&d,0xc04000b4,true,&v);
    assert(!eos_display_access(&d,0xc04000a4,false,&v));
    v = 3;
    eos_display_access(&d,0xc04000b4,true,&v);
    eos_display_access(&d,0xc04000c0,true,&v);
    eos_display_access(&d,0xc04000c4,true,&v);
    v = 15;
    eos_display_access(&d,0xc04000b4,true,&v);
    v = 0;
    assert(eos_display_access(&d,0xc04000a4,false,&v) && v==15);
    eos_display_reset(&d);
    assert(d.enabled && !d.control && !eos_display_access(&d,0xc04000a4,false,&v));
    EosJP51 s = {0};
    eos_jp51_write(&s,0xc0e00004,7);
    assert(!s.mode && eos_jp51_status(&s,11)==11);
    s.enabled=true;
    eos_jp51_write(&s,0xc0e00004,7);
    eos_jp51_write(&s,0xc0e00928,0x100000);
    eos_jp51_write(&s,0xc0e0092c,0x20000000);
    eos_jp51_write(&s,0xc0e00000,0x80000000);
    assert(!s.reset_complete);
    eos_jp51_write(&s,0xc0e0092c,0x110000);
    eos_jp51_write(&s,0xc0e00000,1);
    assert(!eos_jp51_init_irq(&s));
    eos_jp51_write(&s,0xc0e00000,0x80000000);
    assert(eos_jp51_status(&s,5)==0x1000000);
    eos_jp51_write(&s,0xc0e00040,0x600);
    eos_jp51_write(&s,0xc0e00000,1);
    assert(eos_jp51_init_irq(&s) && eos_jp51_status(&s,5)==5);
    eos_jp51_write(&s,0xc0e00004,3);
    assert(!eos_jp51_init_irq(&s));
    eos_jp51_reset(&s);
    assert(s.enabled && !s.firm && !s.mode && !s.ext_stream && !s.reset_complete);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as name:
            binary = Path(name)/'test'
            subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-I',
                            str(Path(__file__).resolve().parent), '-x', 'c', '-', '-o', str(binary)],
                           input=source, text=True, check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == '__main__':
    unittest.main()

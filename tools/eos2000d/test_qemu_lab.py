"""No Canon ROM required. Keep synthetic CPU results separate from private runs."""
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zlib

from . import qemu_lab as lab, startup_frame as frame
from . import qemu_reset_report as report
from .qemu_task_trace import initial_frame


class LabSafetyTests(unittest.TestCase):
    def test_all_flash_profiles(self):
        for profile, (pc, _, tail) in report.FLASH_PROFILES.items():
            cycle = [("write", 6), *(("read", x) for x in bytes.fromhex(profile)), ("read", 2)]
            def bank(pair):
                op, value = pair
                return dict(pc="0x0001D554" if op=="write" else "0x0001D4E4", operation=op, value=value)
            events = [dict(pc=pc)] + [dict(pc="0x0000B444", received_bytes=profile+"00")]*2
            events.extend(map(bank, cycle*2+tail))
            report.check_identity(events, profile)
            for pos in range(len(events)):
                with self.assertRaises(ValueError):
                    report.check_identity(events[:pos]+events[pos+1:], profile)
            for other in set(report.FLASH_PROFILES)-{profile}:
                with self.assertRaises(ValueError):
                    report.check_identity(events, other)

    def test_budget_never_grants_memory(self):
        from . import heap_budget as b, heap_lifetime as h
        a, f, first, last = h.BASE, h.BASE+12, h.FIRST, h.LAST
        size = last - first - 32
        record = dict(pc=h.STOPS[1], capacity=h.END-a, remaining=size,
                      rings=[[[a,first,first,0],[first,a,a,32]],
                             [[f,last,first+32,0],[first+32,f,last,size],[last,first+32,f,1]]])
        self.assertEqual(b.project(record, 512*1024)["largest"], size-512*1024)
        self.assertEqual(b.project(record, size-8)["largest"], 0)
        self.assertEqual(b.project(record, size)["overlaps"], 0)
        self.assertEqual(b.project(record, size+4)["overlaps"], 1)
        self.assertFalse(b.project(record, 0)["reserved_for_ml"])
        for bad in (-4, 1, True, last-first+4):
            with self.assertRaises(ValueError):
                b.project(record, bad)

    def test_store_observer_requires_controls(self):
        from .unattended import check_counts
        f = Mock(case="minimal", symbols=dict.fromkeys(
            ["poweron", "ml_loader", "diagnostic_entry", "diagnostic_done", "handoff"], 0))
        line = "[T7-CPU] steps=9 before=200 heap=3000 tail=0 sentinel=19 high=12345678"
        self.assertEqual(check_counts(line, f)["tail"], 0)
        for bad in ("", line+"\n"+line, line.replace("steps=9","steps=8"),
                    line.replace("sentinel=19","sentinel=0"), line.replace("before=200","before=0"),
                    line.replace("tail=0","tail=3001"), line+"\n[T7-CPU] out-of-order"):
            with self.assertRaises(ValueError):
                check_counts(bad, f)

    def test_poweron_evidence_rejects_mixing(self):
        expected = dict(case="minimal", sha256="f"*64, rejected=False, resident=False, checks=0,
                        body_bytes=300, bss_bytes=1024, crc32=194)
        r = dict(poweron=dict(expected, stack_span=112),
                 command=["qemu", "-device", "loader,file=/tmp/lab.img,addr=0xc80000,force-raw=on,cpu-num=0"],
                 initial_registers="R15=00c80000",
                 stages=[dict(registers="PSR=400001D3 "+" ".join(f"R{i:02}=00000000" for i in range(15)))])
        report.check_poweron(r, expected)
        for bad in (dict(lab={}), dict(command=r["command"]*2), dict(initial_registers="R15=ffff0000"),
                    dict(poweron=dict(r["poweron"], resident=True)),
                    dict(poweron=dict(r["poweron"], sha256="3"*64)),
                    dict(poweron=dict(r["poweron"], stack_span=65536))):
            with self.assertRaises(ValueError):
                report.check_poweron(dict(r, **bad), expected)

    def test_region_size_alias_and_type(self):
        region = "  0000000070000000-00000000700fffff (prio 0, ram): eos.110.lab\r\n"
        lab.check_region(region)
        for bad in ("", region*2, region.replace("ram", "rom"), region.replace("700fffff", "70100000"),
                    region + "  6fffffff-70000000 (prio 0, ram): alias",
                    region.replace("eos.110.lab", "eos.ram")):
            with self.assertRaises(ValueError):
                lab.check_region(bad)

    def test_complete_minimal_execution_required(self):
        path = "loader,file=/private/temp/lab.img,addr=0x70001000,force-raw=on"
        command = ["qemu", "-device", path]
        record = dict(case="minimal", checks=0, crc32=report.COPY_CRC, sha256="1"*64,
                      rejected=False, stages=[*lab.STOPS, "cstart"])
        result = dict(command=command, lab=record)
        report.check_diagnostic(result, "1"*64)
        for bad in (dict(case="target"), dict(checks=False), dict(checks=68), dict(crc32=0),
                    dict(sha256="2"*64), dict(rejected=True), dict(stages=list(lab.STOPS)),
                    dict(stages=list(reversed(record["stages"])))):
            with self.assertRaises(ValueError):
                report.check_diagnostic(dict(result, lab=dict(record, **bad)), "1"*64)
        for bad in (path.replace("70001000", "10001000"), path.replace("file=", "cpu-num=0,file=")):
            with self.assertRaises(ValueError):
                report.check_diagnostic(dict(result, command=["qemu", "-device", bad]), "1"*64)

    def test_identity_copy_and_mode(self):
        copy = dict(matches_rom_source=True, ram_sha256=lab.RAM_COPY_110_SHA256, size=315804,
                    **{k: hex(v) for k, v in lab.RAM_COPY_110.items()})
        record = dict(ram_copy=copy, reset_copy=lab.RESET_COPY, gpio_copy=lab.GPIO_COPY,
                      rom1_sha256=lab.ROM1_110_SHA256, firmware="110", mode="reset-window", sd_only=True)
        registers = "R15=FE0C3A38 PSR=600000d3"
        packet = struct.pack("<16I", *([0]*13), 0x1000, 0, lab.RESUME).hex()
        lab.check_input(record, packet, registers)
        for change in (dict(firmware="130"), dict(rom1_sha256="0"*64), dict(mode="main"),
                       dict(gpio_copy={}), dict(reset_copy={}), dict(sd_only=False),
                       *(dict(ram_copy=dict(copy, **{key: False})) for key in copy)):
            with self.assertRaises(ValueError):
                lab.check_input(dict(record, **change), packet, registers)
        for p, r in ((packet, registers.replace("d3", "13")), (packet[:-8]+"00000000", registers),
                     (packet[:104]+"00000000"+packet[112:], registers)):
            with self.assertRaises(ValueError):
                lab.check_input(record, p, r)

    def test_copy_guard_and_rejection(self):
        source, bss = b"codeEND1", bytes(1024)
        lab.check_copy(source, source, bss, False)
        short = source[:-4] + lab.POISON*4
        lab.check_copy(source, short, lab.POISON*1024, True)
        for body, data, corrupt in ((short, bss, False), (source, bss, True),
                                    (source, bss[:-1]+b"x", False), (b"xxxxEND1", bss, False)):
            with self.assertRaises(ValueError):
                lab.check_copy(source, body, data, corrupt)
        with self.assertRaises(ValueError):
            lab.check_guards(lambda addr, n: b"x" + lab.POISON*(n-1))

    def test_early_stack_integrity_and_reuse(self):
        fresh = frame.PAINT
        used = bytearray(fresh)
        used[frame.TABLE-frame.START:frame.TABLE_END-frame.START] = bytes(1024)
        used[-8:] = b"12345678"
        first = frame.observe(used, 0xff8, filled=False)
        for i in (0, frame.TABLE-frame.START-1, frame.TABLE_END-frame.START,
                  frame.STACK-frame.START-1, frame.STACK-frame.START, 256):
            bad = used.copy()
            bad[i] ^= 1
            with self.assertRaises(ValueError):
                frame.observe(bad, 0xff8, filled=False)
        for sp in (True, 0xc00, 0xff4, 0x1000, 0xff0):
            with self.assertRaises(ValueError):
                frame.observe(used, sp, filled=False)
        with self.assertRaises(ValueError):
            frame.observe(used, 0xff8, filled=True)
        used[frame.TABLE-frame.START:frame.TABLE_END-frame.START] = frame.crc_table()
        second = frame.observe(used, 0xff8, filled=True)
        with self.assertRaises(ValueError):
            frame.reuse(fresh, 0xf80, 0xf84, 0x78, 0x100100)
        saved = fresh[:-4] + struct.pack("<I", 0x100100)
        reuse = frame.reuse(saved, 0xf80, 0xf84, 0x78, 0x100100)
        record = dict(before=frame.digest(fresh), after=frame.digest(fresh),
                      cleared=first, populated=second, reuse=reuse)
        frame.check(record)
        for key in record:
            with self.assertRaises(ValueError):
                frame.check(dict(record, **{key: None}))

    def test_heap_aliases_and_unknown_gaps(self):
        from .heap_lifetime import conflicts
        task = dict(operation="created-tcb", created=dict(pointer="0x141dfc",
                    stack_base="0x14b410", stack_size=1024))
        for base in (0, 0x40000000):
            for addr, word in ((0, "startup"), (0xc80000, "heap"), (0x141dfc, "record"),
                               (0x14b410, "stack"), (0x15400000, "pool"),
                               (0x1ffe0000, "LV_WORK"), (0x100000, "reset")):
                result = conflicts(base+addr, base+addr+1, report.POOL_LISTS, [task])
                self.assertIn(word, " ".join(result["conflicts"]))
                self.assertFalse(result["reserved_for_ml"])
            self.assertEqual(conflicts(base+0xd00000, base+0xd00001, report.POOL_LISTS, []),
                             dict(conflicts=[], reserved_for_ml=False))
        for lo, hi in ((0, 0), (True, 2), (0x1fffffff, 0x40000001), (0x70000000, 0x70000010)):
            with self.assertRaises(ValueError):
                conflicts(lo, hi, {}, [])

    def test_bounded_heap_walk_and_replay(self):
        from . import heap_lifetime as heap
        base, first, last = heap.BASE, heap.FIRST, heap.LAST
        total, available = heap.END-base, last-first
        data = {
            0x35858: [base], base+0x1c: [total, available],
            base: [base,base,0], base+12: [last,first,0],
            first: [base+12,last,available], last: [first,base+12,1],
        }
        def read(address, size):
            return struct.pack("<"+"I"*len(data[address]), *data[address])
        def capture():
            return heap.capture(read, heap.STOPS[0])
        initial = capture()
        self.assertEqual(heap.verify(initial)["allocated"], 0)
        # An isolated service observation is never a QEMU stop.
        standalone = heap.read_rings(read)
        self.assertNotIn("pc", standalone)
        self.assertEqual(heap.verify_rings(standalone)["free_bytes"], available)
        with self.assertRaises(ValueError):
            heap.verify(standalone)
        with self.assertRaises(ValueError):
            heap.capture(read, 0x29898)
        # Coalescing can toggle the low bit without changing block extent.
        standalone["rings"][1][1][3] |= 1
        self.assertEqual(heap.verify_rings(standalone)["free_blocks"], 1)
        standalone["rings"][1][1][3] -= 4
        with self.assertRaises(ValueError):
            heap.verify_rings(standalone)
        for addr in (first, first+1, base+8, last+4, 0xc0220000):
            data[first][1] = addr
            with self.assertRaises(ValueError):
                capture()
        data[first][1] = last
        with self.assertRaises(ValueError):
            heap.capture(lambda a, size: read(a,size)[:-1], heap.STOPS[0])
        data[base] = [first,first,0]
        data[first] = [base,base,32]
        data[base+12][1] = first+32
        data[base+0x1c][1] -= 32
        data[first+32] = [base+12,last,available-32+1]
        data[last][0] = first+32
        second = capture()
        result = dict(stages=[dict(pc=f"0x{p:08X}") for p in heap.STOPS],
                      heap_lifetime=[initial, *(dict(second, pc=p) for p in heap.STOPS[1:])])
        self.assertEqual(heap.check_lifetime(result)[-1]["candidate"], "free list")
        band = dict(before="untouched", reuse="saved LR")
        control = dict(result, repeat=1, command=["qemu"], control_frame=band)
        diagnostic = dict(result, repeat=1, lab={"frame": band})
        heap.compare_control(control, diagnostic)
        for change in (dict(repeat=2), dict(command=["qemu", "-device"]),
                       dict(lab={}), dict(control_frame=dict(band, reuse="other"))):
            with self.assertRaises(ValueError):
                heap.compare_control(dict(control, **change), diagnostic)
        other = dict(initial, rings=[[entry.copy() for entry in ring] for ring in initial["rings"]])
        other["rings"][1][1][-1] ^= 1
        with self.assertRaisesRegex(ValueError, "initial heap differs"):
            heap.compare_control(dict(control, heap_lifetime=[other, *result["heap_lifetime"][1:]]),
                                 diagnostic)
        result["stages"].reverse()
        with self.assertRaises(ValueError):
            heap.check_lifetime(result)
        for addr, index, value in ((base,0,last),(first,2,28),(first,2,36),(last,2,0),
                                   (first+32,0,base),(base+0x1c,1,available)):
            old = data[addr][index]
            data[addr][index] = value
            with self.assertRaises(ValueError):
                capture()
            data[addr][index] = old

    def test_passive_startup_observer(self):
        debugger = Mock()
        data = frame.PAINT
        debugger.memory.side_effect = lambda a, n: data[a-frame.START:a-frame.START+n]
        def observe(pc, sp, observed):
            regs = [0xf84, 0x78] + [0]*11 + [sp, 0x100100, pc]
            lab.observe_memory(debugger, pc, struct.pack("<16I", *regs).hex(), observed)
        with self.assertRaises(ValueError):
            observe(lab.RESUME, 0xff8, {})
        observed = {}
        observe(lab.RESUME, frame.TOP, observed)
        with self.assertRaises(ValueError):
            observe(0xfe0c3a6c, 0xf80, observed)
        data = data[:-4] + struct.pack("<I", 0x100100)
        observe(0xfe0c3a6c, 0xf80, observed)
        self.assertEqual(observed, dict(control_frame=dict(before=frame.digest(frame.PAINT),
                                                          reuse=frame.digest(data))))
        debugger.command.assert_not_called()

    def test_frame_read_bounds(self):
        debugger = Mock()
        debugger.memory.return_value = bytes(64)
        task = dict(stack_base="0x14b410", stack_size=0x100, saved_sp="0x14b4d0")
        self.assertEqual(initial_frame(debugger, task), "00"*64)
        for bad in (dict(stack_base="0x1900"), dict(stack_size=63), dict(stack_size=True),
                    dict(saved_sp="0x14b4d8"), dict(saved_sp="0x14b4c8"),
                    dict(stack_base="0x2d0000", saved_sp="0x2d00c0")):
            with self.assertRaises(ValueError):
                initial_frame(debugger, dict(task, **bad))
        debugger.memory.assert_called_once_with(0x14b4d0, 64)

    def test_creation_context_and_dispatch(self):
        task = dict(pointer="0x141dfc", id="0x10001", entry="0x6000", argument="0x7",
                    object="0x0", stack_base="0x180000", stack_size=256, name_pointer="0x7000",
                    state_byte=1, wait_kind_byte=0, saved_sp="0x1800c0")
        raw = bytearray(84)
        for off, key in ((12, "entry"), (16, "argument"), (28, "stack_base"), (36, "name_pointer"),
                         (48, "pointer"), (64, "id"), (80, "saved_sp")):
            struct.pack_into("<I", raw, off, int(task[key], 16))
        struct.pack_into("<I", raw, 32, 256)
        raw[73] = 1
        task["raw_tcb"] = raw.hex()
        create = dict(operation="created-tcb", created=task, initial_frame="00"*64)
        first = dict(operation="context", current=task, sp="0x180100", pc="0x000041DC")
        load = dict(first, sp="0x1800f0", pc="0x000041F8", registers=["0x0", "0x6000"])
        entered = dict(first, operation="entry", pc=task["entry"])
        with self.assertRaisesRegex(ValueError, "task context"):
            report.check_initial_contexts([create, first, load, entered])
        # Synthetic input has no Canon data. Isolate the independent checks
        # for array relation, field offsets, self, dispatch order and SP.
        with patch.object(report.hashlib, "sha256") as digest:
            digest.return_value.hexdigest.return_value = (
                "5eb221d6cc75e6ec365ca37164bc70248efb5299654ca1216dc7f58649f92c70")
            self.assertEqual(report.check_initial_contexts([create, first, load, entered]), 1)
            for bad in ([create, first, entered], [create, first, first, load], [create, load, first],
                        [create, first], [create, first, dict(load, sp="0x180100")],
                        [create, first, dict(load, registers=["0x0", "0x0"])],
                        [dict(create, initial_frame="00"*63), first, load]):
                with self.assertRaises(ValueError):
                    report.check_initial_contexts(bad)
            for i in (12, 16, 20, 28, 32, 36, 48, 64, 73, 77, 80):
                changed = raw.copy()
                changed[i] ^= 1
                wrong = dict(task, raw_tcb=changed.hex())
                with self.assertRaises(ValueError):
                    report.check_initial_contexts([dict(create, created=wrong), first, load])

    def test_limit_counts_only_later_timer_interrupts(self):
        limit = lab.TraceLimit()
        timer = dict(operation="irq-reason", irq=9)
        self.assertFalse(limit(timer))
        self.assertFalse(limit(dict(operation="switch", pc="0x00001D28", current=dict(name="Other"))))
        self.assertFalse(limit(timer))
        self.assertFalse(limit(dict(operation="switch", pc="0x00001D28", current=dict(name="Startup"))))
        self.assertFalse(limit(dict(timer, irq=0x50)))
        for _ in range(31):
            self.assertFalse(limit(timer))
        self.assertTrue(limit(timer))

    def test_wrong_stills_revision(self):
        with patch.object(lab.subprocess, "check_output", return_value=b"0"*40):
            with self.assertRaises(ValueError):
                lab.export_tests(".", Path("."), "target")

    def test_no_existing_log_directory_or_invalid_firmware(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                lab.run(root, Path(__file__), root)
            with patch.object(lab.card, "validate_roms", return_value=[]):
                with self.assertRaises(FileExistsError):
                    lab.run(root, Path(__file__), root)


@unittest.skipUnless(shutil.which("arm-none-eabi-gcc"), "requires ARM cross compiler")
class LabExecutionTests(unittest.TestCase):
    """Run the same ARM binaries against synthetic read-only input in Unicorn."""
    def test_poweron_before_virtual_reset(self):
        import unicorn as uc
        from unicorn import arm_const as arm
        from .poweron import BASE, SIZE, RESET
        from .unattended import milestones
        for case in ("short", "minimal"):
            with TemporaryDirectory() as d:
                f = lab.build(Path(d)/"fixture", case, poweron=True)
                m = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
                m.mem_map(BASE, SIZE)
                m.mem_write(BASE, f.image)
                m.mem_map(RESET, 4096, uc.UC_PROT_EXEC)
                m.reg_write(arm.UC_ARM_REG_CPSR, 0x400001d3)
                stop = RESET if case == "minimal" else f.symbols["lab_rejected"]
                entered = []
                def observe(machine, address, size, data):
                    if address in milestones(f):
                        entered.append(address)
                m.hook_add(uc.UC_HOOK_CODE, observe)
                m.emu_start(BASE, stop, count=200000)
                self.assertEqual(m.reg_read(arm.UC_ARM_REG_PC), stop)
                self.assertEqual(entered, milestones(f)[:5 if case=="minimal" else 2])
                data = m.mem_read(BASE, SIZE)
                result = f.inspect(data, stop)
                self.assertEqual(result["rejected"], case=="short")
                if case == "minimal":
                    self.assertEqual(m.reg_read(arm.UC_ARM_REG_CPSR), 0x400001d3)
                    self.assertEqual(m.reg_read(arm.UC_ARM_REG_SP), 0)
                for ix in (0, 0x800, 4096, SIZE//2, SIZE-1):
                    bad = data.copy()
                    bad[ix] ^= 1
                    with self.assertRaises(ValueError):
                        f.inspect(bad, stop)

    def test_arm_task_layout_candidates(self):
        for variant in ("V1", "V2", "V2_SMP"):
            command = ["arm-none-eabi-gcc", "-fsyntax-only", "-ffreestanding", "-std=gnu11",
                       "-mcpu=arm946e-s", "-marm", "-iquote", str(lab.ROOT/"src"),
                       "-DCONFIG_TASK_STRUCT_" + variant, str(lab.LAB/"task_offsets.c")]
            result = subprocess.run(command, capture_output=True, text=True)
            if variant == "V2":
                self.assertEqual(result.returncode, 0, result.stderr)
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("static assertion failed", result.stderr)

    def execute(self, case, damage=None):
        import unicorn as uc
        from unicorn import arm_const as arm

        with TemporaryDirectory() as temp:
            test = lab.build(Path(temp)/"build", case)
            sym = test.symbols
            machine = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
            machine.mem_map(lab.DEVICE, 1 << 20)
            machine.mem_write(lab.DEVICE, lab.POISON*(1 << 20))
            machine.mem_write(lab.IMAGE, test.image)
            data = (bytes(range(256))*1234)[:315804]
            machine.mem_map(0, 0x85000, uc.UC_PROT_READ)
            machine.mem_write(0x1900, data)
            writes = []
            if case == "frame":
                machine.mem_protect(0, 4096, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
                machine.mem_write(frame.START, frame.PAINT)
                if damage == "paint":
                    machine.mem_write(frame.STACK, b"x")
                def monitor(emu, access, addr, size, value, context):
                    writes.append((addr, addr+size))
                machine.hook_add(uc.UC_HOOK_MEM_WRITE, monitor, begin=0, end=4095)
            machine.mem_map(lab.RESUME & ~4095, 4096, uc.UC_PROT_EXEC)
            registers = [getattr(arm, "UC_ARM_REG_R%d" % i) for i in range(13)]
            registers += [arm.UC_ARM_REG_SP, arm.UC_ARM_REG_LR, arm.UC_ARM_REG_CPSR]
            machine.reg_write(arm.UC_ARM_REG_CPSR, 0x600000D3)
            for i, reg in enumerate(registers[:-1]):
                machine.reg_write(reg, 0x1000 if i == 13 else 0xf0f00001+i)
            if damage == "mask":
                machine.reg_write(arm.UC_ARM_REG_CPSR, 0x60000053)
            if damage == "sp":
                machine.reg_write(arm.UC_ARM_REG_SP, 0xff8)
            if damage:
                machine.emu_start(sym["lab_start"], sym["lab_rejected"], count=20000)
                self.assertEqual(machine.reg_read(arm.UC_ARM_REG_PC), sym["lab_rejected"])
                self.assertFalse(writes)
                self.assertEqual(machine.mem_read(sym["mailbox"], 16), lab.POISON*16)
                return
            before = [machine.reg_read(r) for r in registers]
            short = case == "short"
            sequence = (lab.STOPS[:2]+("lab_rejected",) if short else lab.STOPS)
            pc = sym["lab_start"]
            for name in sequence[1:] + (() if short else ("cstart",)):
                target = sym.get(name, lab.RESUME)
                machine.emu_start(pc, target, timeout=5_000_000, count=5_000_000)
                pc = machine.reg_read(arm.UC_ARM_REG_PC)
                self.assertEqual(pc, target, name)
                if name in ("diagnostic_entry", "lab_rejected"):
                    body = machine.mem_read(lab.BODY, sym["_body_end"]-lab.BODY)
                    bss = machine.mem_read(sym["_bss_start"], sym["_bss_end"]-sym["_bss_start"])
                    lab.check_copy(test.image[4096:], body, bss, short)
                if case == "frame" and name in ("diagnostic_entry", "diagnostic_done"):
                    frame.observe(machine.mem_read(frame.START, len(frame.PAINT)),
                                  machine.reg_read(arm.UC_ARM_REG_SP), filled=name == "diagnostic_done")
            if case == "frame":
                self.assertTrue(writes)
                self.assertTrue(all((frame.TABLE <= lo < hi <= frame.TABLE_END) or
                                    (frame.STACK <= lo < hi <= frame.TOP) for lo, hi in writes))
                self.assertEqual(machine.mem_read(frame.START, len(frame.PAINT)), frame.PAINT)
            lab.check_guards(machine.mem_read)
            self.assertEqual(data, machine.mem_read(0x1900, len(data)))
            mailbox = machine.mem_read(sym["mailbox"], 16)
            if short:
                self.assertEqual(mailbox, struct.pack("<I", 1) + lab.POISON*12)
            else:
                self.assertEqual(before, [machine.reg_read(r) for r in registers])
                self.assertEqual(struct.unpack("<4I", mailbox), (2, zlib.crc32(data), 0, 0))
            return hashlib.sha256(test.image).hexdigest()

    def test_transient_stack_and_guest_rejections(self):
        self.execute("frame")
        for damage in ("paint", "mask", "sp"):
            with self.subTest(damage=damage):
                self.execute("frame", damage)

    def test_relocation_crc_and_register_return(self):
        self.assertNotEqual(self.execute("minimal"), self.execute("short"))

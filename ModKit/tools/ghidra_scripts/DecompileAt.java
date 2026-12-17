// Decompiles functions in a Ghidra program by RVA.
// Usage: -postScript DecompileAt.java 4adcc80 4ab4d70:1
// Each argument is <rva>[:<callee-depth>]. Depth 1 also prints direct callees.
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import java.util.Comparator;
import java.util.HashSet;
import java.util.Set;
import java.util.TreeSet;

public class DecompileAt extends GhidraScript {
    private final Set<Long> done = new HashSet<>();
    private DecompInterface ifc;

    @Override
    public void run() throws Exception {
        ifc = new DecompInterface();
        ifc.setOptions(new DecompileOptions());
        ifc.openProgram(currentProgram);
        println("imageBase=" + currentProgram.getImageBase() +
                " min=" + currentProgram.getMemory().getMinAddress() +
                " max=" + currentProgram.getMemory().getMaxAddress());
        for (String arg : getScriptArgs()) {
            String[] parts = arg.split(":");
            long absolute = Long.parseLong(parts[0].replace("0x", ""), 16);
            int depth = parts.length > 1 ? Integer.parseInt(parts[1]) : 0;
            Address addr = currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(absolute);
            Function f = ensure(addr);
            if (f == null) {
                println("NO FUNCTION " + arg + " at " + addr);
                continue;
            }
            show(f, depth);
        }
    }

    private Function ensure(Address addr) throws Exception {
        if (currentProgram.getMemory().getBlock(addr) == null) return null;
        if (!currentProgram.getListing().getInstructions(addr, true).hasNext()) {
            DisassembleCommand cmd = new DisassembleCommand(addr, null, true);
            cmd.applyTo(currentProgram, monitor);
        }
        Function f = getFunctionAt(addr);
        if (f == null) {
            CreateFunctionCmd cmd = new CreateFunctionCmd(addr);
            cmd.applyTo(currentProgram, monitor);
            f = getFunctionAt(addr);
        }
        return f;
    }

    private void show(Function f, int depth) throws Exception {
        long key = f.getEntryPoint().getOffset();
        if (!done.add(key)) return;
        DecompileResults res = ifc.decompileFunction(f, 120, monitor);
        println("\n===== " + f.getName() + " @ " + f.getEntryPoint() + " =====");
        if (!res.decompileCompleted()) {
            println("DECOMP FAILED: " + res.getErrorMessage());
            return;
        }
        println(res.getDecompiledFunction().getC());
        if (depth <= 0) return;
        Set<Function> callees = new TreeSet<>(Comparator.comparing(x -> x.getEntryPoint().getOffset()));
        for (Instruction ins : currentProgram.getListing().getInstructions(f.getBody(), true)) {
            try {
                if (!ins.getFlowType().isCall()) continue;
                for (Address target : ins.getFlows()) {
                    Function cf = ensure(target);
                    if (cf != null && !cf.getEntryPoint().equals(f.getEntryPoint())) callees.add(cf);
                }
            } catch (Exception ignored) {
            }
        }
        for (Function cf : callees) show(cf, depth - 1);
    }
}

import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.DataType;
import ghidra.program.model.data.PointerDataType;
import ghidra.program.model.data.VoidDataType;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.Parameter;
import ghidra.program.model.listing.ParameterImpl;
import ghidra.program.model.symbol.SourceType;
import java.io.BufferedReader;
import java.io.FileReader;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

public class DecompileRig extends GhidraScript {
    private static final long BASE = 0x180000000L;
    private final Map<Long, String[]> map = new HashMap<>();
    private final Set<Long> applied = new HashSet<>();
    private DecompInterface ifc;

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 2) {
            println("usage: DecompileRig.java methods.tsv rva [rva ...]");
            return;
        }
        loadMap(args[0]);
        ifc = new DecompInterface();
        ifc.setOptions(new DecompileOptions());
        ifc.openProgram(currentProgram);
        println("imageBase=" + currentProgram.getImageBase() + " methods=" + map.size());
        for (int i = 1; i < args.length; i++) {
            long rva = Long.parseLong(args[i].replace("0x", ""), 16);
            Address addr = currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(BASE + rva);
            Function f = ensure(addr);
            if (f == null) {
                println("NO FUNCTION " + args[i]);
                continue;
            }
            apply(f, rva);
            for (Instruction ins : currentProgram.getListing().getInstructions(f.getBody(), true)) {
                try {
                    if (!ins.getFlowType().isCall()) continue;
                    for (Address target : ins.getFlows()) {
                        long trva = target.getOffset() - BASE;
                        if (!map.containsKey(trva)) continue;
                        Function cf = ensure(target);
                        if (cf != null) apply(cf, trva);
                    }
                } catch (Exception ignored) {
                }
            }
            show(f);
        }
    }

    private void loadMap(String path) throws Exception {
        try (BufferedReader br = new BufferedReader(new FileReader(path))) {
            String line;
            while ((line = br.readLine()) != null) {
                String[] p = line.split("\t");
                if (p.length < 5) continue;
                map.put(Long.parseLong(p[0], 16), new String[] { p[1], p[2], p[3], p[4] });
            }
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

    private static String sanitize(String name) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < name.length(); i++) {
            char c = name.charAt(i);
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_') sb.append(c);
            else sb.append('_');
        }
        String s = sb.toString();
        if (s.length() > 120) s = s.substring(s.length() - 120);
        return s;
    }

    private void apply(Function f, long rva) {
        if (!applied.add(rva)) return;
        String[] info = map.get(rva);
        if (info == null) return;
        String name = sanitize(info[0]);
        boolean isStatic = "1".equals(info[1]);
        int nparams = Integer.parseInt(info[2]);
        boolean isVoid = "1".equals(info[3]);
        try {
            f.setName(name, SourceType.USER_DEFINED);
        } catch (Exception ignored) {
        }
        try {
            f.setCallingConvention("__fastcall");
        } catch (Exception ignored) {
        }
        try {
            for (int i = f.getParameterCount() - 1; i >= 0; i--) f.removeParameter(i);
        } catch (Exception ignored) {
        }
        try {
            DataType ptr = new PointerDataType();
            f.setReturnType(isVoid ? VoidDataType.dataType : ptr, SourceType.USER_DEFINED);
            if (!isStatic) f.addParameter(new ParameterImpl("self", ptr, currentProgram), SourceType.USER_DEFINED);
            for (int i = 0; i < nparams; i++)
                f.addParameter(new ParameterImpl("a" + i, ptr, currentProgram), SourceType.USER_DEFINED);
            f.addParameter(new ParameterImpl("method", ptr, currentProgram), SourceType.USER_DEFINED);
        } catch (Exception ignored) {
        }
    }

    private void show(Function f) {
        DecompileResults res = ifc.decompileFunction(f, 180, monitor);
        println("\n===== " + f.getName() + " @ " + f.getEntryPoint() + " =====");
        if (!res.decompileCompleted()) {
            println("DECOMP FAILED: " + res.getErrorMessage());
            return;
        }
        println(res.getDecompiledFunction().getC());
    }
}

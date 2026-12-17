import ghidra.app.script.GhidraScript;
import ghidra.program.model.symbol.Symbol;
import ghidra.program.model.symbol.SymbolIterator;

public class SearchSymbols extends GhidraScript {
    @Override
    public void run() throws Exception {
        String needle = getScriptArgs().length > 0 ? getScriptArgs()[0] : "Cosmetic";
        SymbolIterator it = currentProgram.getSymbolTable().getAllSymbols(true);
        int found = 0;
        while (it.hasNext()) {
            Symbol s = it.next();
            String n = s.getName();
            if (n.contains(needle)) {
                println(s.getAddress() + " " + s.getSymbolType() + " " + n);
                found++;
                if (found > 200) break;
            }
        }
        println("matches=" + found);
    }
}

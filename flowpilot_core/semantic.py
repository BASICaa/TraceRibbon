"""Opt-in compiler comparisons. Source is supplied in memory, never as a workspace path."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


TS = r"""
const ts=require(process.argv[1]), raw=JSON.parse(require('fs').readFileSync(0,'utf8'))
const files=new Map(Object.entries(raw).map(([name,value])=>['/'+name,value]))
const options={allowJs:true,checkJs:true,noEmit:true,noLib:true,types:[],jsx:ts.JsxEmit.Preserve,
 module:ts.ModuleKind.ESNext,moduleResolution:ts.ModuleResolutionKind.Bundler,
 baseUrl:'/',paths:{'@/*':['src/*']}}
if(!files.has('/tsconfig.json'))delete options.paths
files.delete('/tsconfig.json')
const host={getSourceFile:(p,v)=>files.has(p)?ts.createSourceFile(p,files.get(p),v,true):undefined,
 getDefaultLibFileName:()=>'',writeFile:()=>{},getCurrentDirectory:()=>'/',
 getCanonicalFileName:p=>p,useCaseSensitiveFileNames:()=>true,getNewLine:()=>'\n',
 fileExists:p=>files.has(p),readFile:p=>files.get(p)}
const program=ts.createProgram([...files.keys()],options,host), checker=program.getTypeChecker()
const calls=[], diagnostics=[]
for(const src of program.getSourceFiles()){
 for(const d of program.getSemanticDiagnostics(src)){
  if(diagnostics.length<100)diagnostics.push([src.fileName.slice(1),d.code,d.start])
 }
 const visit=node=>{
  if(ts.isCallExpression(node)&&calls.length<20000){
   const decl=checker.getResolvedSignature(node)?.declaration
   if(decl?.body&&decl.name&&files.has(decl.getSourceFile().fileName)){
    const pos=src.getLineAndCharacterOfPosition(node.getStart(src))
    const col=Buffer.byteLength(src.text.slice(src.getPositionOfLineAndCharacter(pos.line,0),node.getStart(src)))
    const dst=decl.getSourceFile()
    calls.push([src.fileName.slice(1),pos.line+1,col,dst.fileName.slice(1),Buffer.byteLength(dst.text.slice(0,decl.name.getStart())),Buffer.byteLength(dst.text.slice(0,decl.name.end))])
   }
  }
  ts.forEachChild(node,visit)
 }
 visit(src)
}
process.stdout.write(JSON.stringify({version:ts.version,calls,diagnostics}))
"""


def trusted(name, root):
    value = os.environ.get("TRACERIBBON_"+name)
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        return None
    path = path.resolve()
    return path if path.is_file() and not path.is_relative_to(Path(root).resolve()) else None


def typescript(graph, sources, root):
    try:
        node, compiler = trusted("NODE", root), trusted("TYPESCRIPT", root)
        if not node or not compiler:
            return
        files = {k:v.decode() for k,v in sources.items() if k.endswith((".ts",".tsx",".js",".jsx")) or (k=="tsconfig.json" and v==b"src")}
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([node, "--max-old-space-size=384", "-e", TS, compiler],
                                    input=json.dumps(files).encode(), cwd=tmp, timeout=15,
                                    env={"SystemRoot":os.environ.get("SystemRoot","")},
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        data = json.loads(result.stdout)
        verified = {tuple(row) for row in data["calls"]}
        matches = 0
        for edge in graph.links:
            target = graph.nodes.get(edge["target"])
            if edge["verb"] == "calls" and target and (
                    edge["path"],edge["line"],edge["column"],target["path"],*target.get("name_span",[])) in verified:
                edge["compiler_match"] = True
                matches += 1
        graph.semantic = dict(mode="TypeScript comparison", version=data["version"], matches=matches,
                              diagnostics=data["diagnostics"], reason="Workspace inputs only. External typings omitted.")
    except (OSError, ValueError, subprocess.SubprocessError):
        graph.semantic["reason"] = "TypeScript helper unavailable or timed out"

ROSLYN = r"""
$ErrorActionPreference='Stop'
$groups=ConvertFrom-Json -AsHashtable -InputObject ([Console]::In.ReadToEnd())
$refs=[Microsoft.CodeAnalysis.MetadataReference[]]@([Microsoft.CodeAnalysis.MetadataReference]::CreateFromFile([object].Assembly.Location))
$calls=[Collections.Generic.List[object]]::new()
foreach($group in $groups.Values){
 $trees=[Microsoft.CodeAnalysis.SyntaxTree[]]@(foreach($file in $group.Keys){
  [Microsoft.CodeAnalysis.CSharp.CSharpSyntaxTree]::ParseText([string]$group[$file],$null,$file)
 })
 $comp=[Microsoft.CodeAnalysis.CSharp.CSharpCompilation]::Create('Probe',$trees,$refs)
 foreach($tree in $trees){
  $model=$comp.GetSemanticModel($tree)
  foreach($node in $tree.GetRoot().DescendantNodes()){
   if($node -isnot [Microsoft.CodeAnalysis.CSharp.Syntax.InvocationExpressionSyntax]){continue}
   $symbol=[Microsoft.CodeAnalysis.CSharp.CSharpExtensions]::GetSymbolInfo($model,$node).Symbol
   if($symbol.DeclaringSyntaxReferences.Length -ne 1){continue}
   $decl=$symbol.DeclaringSyntaxReferences[0].GetSyntax([Threading.CancellationToken]::None)
   $calls.Add(@($tree.FilePath,$node.SpanStart,$symbol.DeclaringSyntaxReferences[0].SyntaxTree.FilePath,$decl.SpanStart))
   if($calls.Count -ge 10000){throw 'budget'}
  }
 }
}
ConvertTo-Json -Compress -Depth 5 -InputObject @{version=[Microsoft.CodeAnalysis.CSharp.CSharpCompilation].Assembly.GetName().Version.ToString();calls=$calls}
"""


def roslyn(graph, sources, root):
    """Use only the opted-in PowerShell host's bundled compiler and core library."""
    try:
        host = trusted("ROSLYN_PWSH", root)
        if not host:
            return
        groups = {}
        for path,owner in graph.owners.items():
            if path not in graph.conditional and path not in graph.errors:
                groups.setdefault(owner or path,{})[path] = sources[path].decode()
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([host,"-NoLogo","-NoProfile","-NonInteractive","-Command",ROSLYN],
                                    input=json.dumps(groups).encode(), cwd=tmp, timeout=15,
                                    env={"SystemRoot":os.environ.get("SystemRoot",""),"PSModulePath":"","DOTNET_GCHeapHardLimit":"18000000",
                                         "POWERSHELL_TELEMETRY_OPTOUT":"1","HOME":tmp,"TEMP":tmp,"TMP":tmp},
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        data = json.loads(result.stdout)
        verified = {tuple(row) for row in data["calls"]}
        offsets = {}
        def position(item):
            path = item["path"]
            if path not in offsets:
                base, starts = 0, []
                for line in sources[path].split(b"\n"):
                    starts.append((base,line))
                    base += len(line.decode().encode("utf-16-le"))//2 + 1
                offsets[path] = starts
            base,line = offsets[path][item["line"]-1]
            return base + len(line[:item["column"]].decode().encode("utf-16-le"))//2

        matches = 0
        for edge in graph.links:
            target = graph.nodes.get(edge["target"])
            if edge["verb"]=="calls" and target and (
                    edge["path"],position(edge),target["path"],position(target)) in verified:
                edge["compiler_match"] = True
                matches += 1
        graph.semantic = dict(mode="Roslyn comparison",version=data["version"],matches=matches,
                              reason="Per project, core library only. Conditional files excluded.")
    except (OSError,ValueError,subprocess.SubprocessError,KeyError,TypeError):
        graph.semantic["reason"] = "Roslyn unavailable or timed out · syntax only"

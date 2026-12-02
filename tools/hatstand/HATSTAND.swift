// HATSTAND launcher: a tiny program whose file name is what System Settings > Login Items shows.
// It starts the Python runtime as a child and waits (so launchd's job is this named binary), forwards SIGTERM, exits with the child's code.
// Usage (set by the LaunchAgent): HATSTAND <runtime.py> [runtime args]. No network, no model.
import Foundation
let args = Array(CommandLine.arguments.dropFirst())
guard let script = args.first else { FileHandle.standardError.write("HATSTAND: runtime path missing\n".data(using: .utf8)!); exit(64) }
let p = Process()
p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
p.arguments = ["-I", "-B", script] + args.dropFirst()
signal(SIGTERM, SIG_IGN)
let src = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
src.setEventHandler { p.terminate() }
src.resume()
do { try p.run() } catch { FileHandle.standardError.write("HATSTAND: cannot start runtime\n".data(using: .utf8)!); exit(70) }
p.waitUntilExit()
exit(p.terminationStatus)

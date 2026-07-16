import { useEffect, useRef, useCallback } from "react";
import { Terminal as XTerminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { Readline } from "xterm-readline";
import { TerminalInterface } from "../pyodide-console";
import "@xterm/xterm/css/xterm.css";
import "./Terminal.css";

interface TerminalProps {
  terminalInterface: TerminalInterface;
  onInterrupt: () => void;
  getCompletions: (line: string) => string[];
  cwd: string;
}

export default function Terminal({
  terminalInterface,
  onInterrupt,
  getCompletions,
  cwd,
}: TerminalProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const terminalRef = useRef<XTerminal | null>(null);
  const readlineRef = useRef<Readline | null>(null);
  const fitAddonRef = useRef<FitAddon | null>(null);

  const handleKeyDown = useCallback(
    (event: KeyboardEvent) => {
      // Prevent Tab from leaving the terminal
      if (event.key === "Tab") {
        event.stopPropagation();
      }

      // Ctrl+C to interrupt
      if (event.key === "c" && event.ctrlKey) {
        onInterrupt();
        if (readlineRef.current) {
          readlineRef.current.write("\n");
        }
      }
    },
    [onInterrupt]
  );

  useEffect(() => {
    if (!containerRef.current || terminalRef.current) {
      return;
    }

    // Determine if dark mode is active
    const isDark = window.matchMedia("(prefers-color-scheme: dark)").matches;

    const terminal = new XTerminal({
      theme: isDark
        ? {
            background: "#1e1e1e",
            foreground: "#e0e0e0",
            cursor: "#e0e0e0",
            selectionBackground: "#4d4d4d",
          }
        : {
            background: "#ffffff",
            foreground: "#111111",
            cursor: "#111111",
            selectionBackground: "#99ccff",
          },
      fontFamily: 'Menlo, Monaco, "Courier New", monospace',
      fontSize: 14,
      screenReaderMode: true,
      cursorBlink: true,
    });

    const fitAddon = new FitAddon();
    const readline = new Readline();

    terminal.loadAddon(fitAddon);
    terminal.loadAddon(readline);
    terminal.open(containerRef.current);

    terminal.element?.setAttribute("aria-label", "Python Terminal");
    terminal.element?.setAttribute("tabindex", "0");

    fitAddon.fit();

    terminalRef.current = terminal;
    fitAddonRef.current = fitAddon;
    readlineRef.current = readline;

    // Set up terminal interface methods
    terminalInterface.println = (msg: string) => {
      readline.println(msg);
    };

    terminalInterface.write = (msg: string) => {
      readline.write(msg);
    };

    terminalInterface.clear = () => {
      terminal.write("\x1b[2J\x1b[H");
    };

    terminalInterface.read = async (prompt: string): Promise<string> => {
      return readline.read(prompt);
    };

    // Set up resize observer with debounce to prevent prompt duplication on initial render
    let resizeTimeout: number | undefined;
    const resizeObserver = new ResizeObserver(() => {
      clearTimeout(resizeTimeout);
      resizeTimeout = window.setTimeout(() => {
        fitAddon.fit();
      }, 100);
    });
    resizeObserver.observe(containerRef.current);

    // Add keyboard listener
    containerRef.current.addEventListener("keydown", handleKeyDown, true);

    // Listen for theme changes
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const handleThemeChange = (e: MediaQueryListEvent) => {
      terminal.options.theme = e.matches
        ? {
            background: "#1e1e1e",
            foreground: "#e0e0e0",
            cursor: "#e0e0e0",
            selectionBackground: "#4d4d4d",
          }
        : {
            background: "#ffffff",
            foreground: "#111111",
            cursor: "#111111",
            selectionBackground: "#99ccff",
          };
    };
    mediaQuery.addEventListener("change", handleThemeChange);

    return () => {
      clearTimeout(resizeTimeout);
      resizeObserver.disconnect();
      mediaQuery.removeEventListener("change", handleThemeChange);
      containerRef.current?.removeEventListener("keydown", handleKeyDown, true);
      terminal.dispose();
    };
  }, [handleKeyDown, terminalInterface]);

  return (
    <div className="terminal-panel" role="region" aria-label="Terminal Pane">
      <div className="panel-header">
        <h3>Terminal</h3>
        <span className="terminal-cwd">{cwd}</span>
      </div>
      <div className="terminal-container" ref={containerRef} />
    </div>
  );
}

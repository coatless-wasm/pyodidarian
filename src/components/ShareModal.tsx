import { useState, useCallback, useEffect, useRef } from "react";
import { FaTimes, FaCopy, FaCheck } from "react-icons/fa";
import { Tab } from "../types/tabs";
import { buildShareUrl, FileData } from "../url-config";
import "./ShareModal.css";

interface ShareModalProps {
  isOpen: boolean;
  onClose: () => void;
  tabs: Tab[];
}

interface ModeState {
  editor: boolean;
  terminal: boolean;
  files: boolean;
  plot: boolean;
}

export default function ShareModal({ isOpen, onClose, tabs }: ShareModalProps) {
  const [copied, setCopied] = useState(false);
  const [autorun, setAutorun] = useState(false);
  const [mode, setMode] = useState<ModeState>({
    editor: true,
    terminal: true,
    files: true,
    plot: true,
  });
  const inputRef = useRef<HTMLInputElement>(null);

  // Generate shareable URL
  const generateShareUrl = useCallback(() => {
    const files: FileData[] = tabs.map((tab) => ({
      name: tab.name,
      content: tab.content,
    }));

    return buildShareUrl({
      files,
      mode,
      autorun,
    });
  }, [tabs, mode, autorun]);

  const shareUrl = generateShareUrl();

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (err) {
      // Fallback for older browsers
      if (inputRef.current) {
        inputRef.current.select();
        document.execCommand("copy");
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }
    }
  }, [shareUrl]);

  const handleModeChange = (panel: keyof ModeState) => {
    setMode((prev) => ({
      ...prev,
      [panel]: !prev[panel],
    }));
  };

  // Reset state when modal opens
  useEffect(() => {
    if (isOpen) {
      setCopied(false);
    }
  }, [isOpen]);

  // Handle escape key
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && isOpen) {
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div className="share-modal-overlay" onClick={onClose}>
      <div className="share-modal" onClick={(e) => e.stopPropagation()}>
        <div className="share-modal-header">
          <h3>Share Code</h3>
          <button className="share-modal-close" onClick={onClose} title="Close">
            <FaTimes />
          </button>
        </div>
        <div className="share-modal-content">
          <div className="share-section">
            <label className="share-section-label">Files to share</label>
            <div className="share-files-list">
              {tabs.map((tab) => (
                <span key={tab.id} className="share-file-chip">
                  {tab.name}
                </span>
              ))}
            </div>
          </div>

          <div className="share-section">
            <label className="share-section-label">Visible panels</label>
            <div className="share-checkboxes">
              <label className="share-checkbox">
                <input
                  type="checkbox"
                  checked={mode.editor}
                  onChange={() => handleModeChange("editor")}
                />
                <span>Editor</span>
              </label>
              <label className="share-checkbox">
                <input
                  type="checkbox"
                  checked={mode.terminal}
                  onChange={() => handleModeChange("terminal")}
                />
                <span>Terminal</span>
              </label>
              <label className="share-checkbox">
                <input
                  type="checkbox"
                  checked={mode.files}
                  onChange={() => handleModeChange("files")}
                />
                <span>Files</span>
              </label>
              <label className="share-checkbox">
                <input
                  type="checkbox"
                  checked={mode.plot}
                  onChange={() => handleModeChange("plot")}
                />
                <span>Plot</span>
              </label>
            </div>
          </div>

          <div className="share-section">
            <label className="share-checkbox autorun-checkbox">
              <input
                type="checkbox"
                checked={autorun}
                onChange={() => setAutorun(!autorun)}
              />
              <span>Auto-run code on load</span>
            </label>
          </div>

          <div className="share-section">
            <label className="share-section-label">Share URL</label>
            <div className="share-url-container">
              <input
                ref={inputRef}
                type="text"
                value={shareUrl}
                readOnly
                className="share-url-input"
                onClick={(e) => (e.target as HTMLInputElement).select()}
              />
              <button
                className={`share-copy-button ${copied ? "copied" : ""}`}
                onClick={handleCopy}
                title={copied ? "Copied!" : "Copy to clipboard"}
              >
                {copied ? <FaCheck /> : <FaCopy />}
                {copied ? "Copied!" : "Copy"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

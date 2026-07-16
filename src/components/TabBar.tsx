import { useState, useRef, useEffect } from "react";
import { FaPlus, FaTimes, FaPlay, FaFileAlt, FaShareAlt } from "react-icons/fa";
import { Tab } from "../types/tabs";
import "./TabBar.css";

interface TabBarProps {
  tabs: Tab[];
  activeTabId: string;
  onTabSelect: (tabId: string) => void;
  onTabClose: (tabId: string) => void;
  onTabCreate: () => void;
  onTabRename: (tabId: string, newName: string) => void;
  onRunCode: () => void;
  onRunAll: () => void;
  onShare: () => void;
}

export default function TabBar({
  tabs,
  activeTabId,
  onTabSelect,
  onTabClose,
  onTabCreate,
  onTabRename,
  onRunCode,
  onRunAll,
  onShare,
}: TabBarProps) {
  const [renamingTabId, setRenamingTabId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const renameInputRef = useRef<HTMLInputElement>(null);

  const startRename = (tab: Tab) => {
    setRenamingTabId(tab.id);
    setRenameValue(tab.name);
  };

  const confirmRename = () => {
    if (renamingTabId && renameValue.trim()) {
      const finalName = renameValue.trim().endsWith(".py")
        ? renameValue.trim()
        : `${renameValue.trim()}.py`;
      onTabRename(renamingTabId, finalName);
    }
    setRenamingTabId(null);
  };

  const cancelRename = () => {
    setRenamingTabId(null);
  };

  // Focus input when rename starts
  useEffect(() => {
    if (renamingTabId && renameInputRef.current) {
      renameInputRef.current.focus();
      renameInputRef.current.select();
    }
  }, [renamingTabId]);

  return (
    <div className="tab-bar">
      <div className="tabs-container">
        {tabs.map((tab) => (
          <div
            key={tab.id}
            className={`tab ${tab.id === activeTabId ? "active" : ""}`}
            onClick={() => onTabSelect(tab.id)}
            onDoubleClick={(e) => {
              e.stopPropagation();
              startRename(tab);
            }}
            title={tab.filePath || tab.name}
          >
            {renamingTabId === tab.id ? (
              <input
                ref={renameInputRef}
                className="tab-rename-input"
                value={renameValue}
                onChange={(e) => setRenameValue(e.target.value)}
                onBlur={confirmRename}
                onKeyDown={(e) => {
                  if (e.key === "Enter") confirmRename();
                  if (e.key === "Escape") cancelRename();
                }}
                onClick={(e) => e.stopPropagation()}
              />
            ) : (
              <span className="tab-name">
                {tab.isModified && <span className="modified-indicator">*</span>}
                {tab.name}
              </span>
            )}
            {tabs.length > 1 && renamingTabId !== tab.id && (
              <button
                className="tab-close"
                onClick={(e) => {
                  e.stopPropagation();
                  onTabClose(tab.id);
                }}
                title="Close tab"
              >
                <FaTimes />
              </button>
            )}
          </div>
        ))}
        <button className="tab-add" onClick={onTabCreate} title="New file">
          <FaPlus />
        </button>
      </div>
      <div className="tab-actions">
        <button onClick={onRunCode} title="Run selected code (Ctrl/Cmd+Enter)">
          <FaPlay /> Run
        </button>
        <button onClick={onRunAll} title="Run all code (Ctrl/Cmd+Shift+Enter)">
          <FaFileAlt /> Run All
        </button>
        <button onClick={onShare} title="Share code">
          <FaShareAlt /> Share
        </button>
      </div>
    </div>
  );
}

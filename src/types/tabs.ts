export interface Tab {
  id: string;
  name: string;
  filePath: string | null;
  content: string;
  isModified: boolean;
  savedContent: string;
}

export interface EditorViewState {
  tabId: string;
  cursorPosition: number;
  scrollTop: number;
  scrollLeft: number;
  selection: { anchor: number; head: number } | null;
}

export interface TabsState {
  tabs: Tab[];
  activeTabId: string;
  untitledCounter: number;
}

export function createTab(
  name: string,
  content: string = "",
  filePath: string | null = null
): Tab {
  return {
    id: crypto.randomUUID(),
    name,
    filePath,
    content,
    isModified: false,
    savedContent: content,
  };
}

export function createInitialTab(content: string = ""): Tab {
  return createTab("Untitled1.py", content);
}

export function createNewUntitledTab(counter: number): Tab {
  return createTab(`Untitled${counter}.py`, "");
}

export function getInitialTabsState(initialCode: string = ""): TabsState {
  const initialTab = createInitialTab(initialCode);
  return {
    tabs: [initialTab],
    activeTabId: initialTab.id,
    untitledCounter: 1,
  };
}

export interface FileData {
  name: string;
  content: string;
}

export function getTabsStateFromFiles(files: FileData[]): TabsState {
  if (files.length === 0) {
    return getInitialTabsState("");
  }

  const tabs = files.map((file) => createTab(file.name, file.content));
  return {
    tabs,
    activeTabId: tabs[0].id,
    untitledCounter: 0,
  };
}

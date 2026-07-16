import { useState, useEffect, useRef, useCallback, ChangeEvent } from "react";
import TreeView, { flattenTree, INode, ITreeViewProps } from "react-accessible-treeview";
import {
  FaFolder,
  FaFolderOpen,
  FaRegFile,
  FaFileUpload,
  FaFileDownload,
  FaFileAlt,
  FaFolderPlus,
  FaFileCode,
  FaTimesCircle,
  FaSyncAlt,
} from "react-icons/fa";
import JSZip from "jszip";
import type { PyodideInterface } from "pyodide";
import { FilesInterface } from "../pyodide-console";
import { PyodideEngineDriver } from "../engine/pyodide-driver";
import "./Files.css";

interface FilesProps {
  driverRef: React.MutableRefObject<PyodideEngineDriver | null>;
  filesInterface: FilesInterface;
}

interface TreeNode {
  id: number;
  name: string;
  children?: TreeNode[];
  metadata?: { type: "file" | "folder"; path: string };
}

const FolderIcon = ({ isOpen }: { isOpen: boolean }) =>
  isOpen ? (
    <FaFolderOpen className="icon icon-folder" />
  ) : (
    <FaFolder className="icon icon-folder" />
  );

let nodeIdCounter = 1;

function buildTreeFromFS(
  pyodide: PyodideInterface,
  path: string = "/home/pyodide"
): TreeNode {
  const id = nodeIdCounter++;
  const name = path === "/home/pyodide" ? "home" : path.split("/").pop() || "";

  try {
    const entries = pyodide.FS.readdir(path).filter(
      (e: string) => e !== "." && e !== ".."
    );

    const children: TreeNode[] = [];

    for (const entry of entries) {
      const fullPath = path === "/" ? `/${entry}` : `${path}/${entry}`;
      try {
        const stat = pyodide.FS.stat(fullPath);
        const isDir = pyodide.FS.isDir(stat.mode);

        if (isDir) {
          children.push(buildTreeFromFS(pyodide, fullPath));
        } else {
          children.push({
            id: nodeIdCounter++,
            name: entry,
            metadata: { type: "file", path: fullPath },
          });
        }
      } catch {
        // Skip inaccessible entries
      }
    }

    // Sort: folders first, then files, alphabetically
    children.sort((a, b) => {
      const aIsFolder = a.metadata?.type === "folder" || a.children !== undefined;
      const bIsFolder = b.metadata?.type === "folder" || b.children !== undefined;
      if (aIsFolder && !bIsFolder) return -1;
      if (!aIsFolder && bIsFolder) return 1;
      return a.name.localeCompare(b.name);
    });

    return {
      id,
      name,
      children,
      metadata: { type: "folder", path },
    };
  } catch {
    return {
      id,
      name,
      metadata: { type: "folder", path },
    };
  }
}

export default function Files({ driverRef, filesInterface }: FilesProps) {
  const [treeData, setTreeData] = useState<INode[]>(
    flattenTree({ name: "", children: [] })
  );
  const [selectedNode, setSelectedNode] = useState<INode | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const uploadRef = useRef<HTMLInputElement>(null);

  const refreshFilesystem = useCallback(async () => {
    if (!driverRef.current) return;

    nodeIdCounter = 1;
    const tree = buildTreeFromFS(driverRef.current.pyodide);
    const flatTree = flattenTree({
      name: "root",
      children: [tree],
      metadata: { type: "folder", path: "/" },
    });

    // Mark folders as branches
    flatTree.forEach((node) => {
      if (
        node.metadata?.type === "folder" ||
        (node.children && node.children.length > 0)
      ) {
        node.isBranch = true;
      }
    });

    setTreeData(flatTree);
  }, [driverRef]);

  useEffect(() => {
    filesInterface.refreshFilesystem = refreshFilesystem;

    // Initial load once the driver has booted
    const checkReady = setInterval(() => {
      if (driverRef.current) {
        clearInterval(checkReady);
        refreshFilesystem();
      }
    }, 500);

    return () => clearInterval(checkReady);
  }, [filesInterface, driverRef, refreshFilesystem]);

  const getNodePath = (node: INode): string => {
    return (node.metadata?.path as string) || "";
  };

  const isFolder = (node: INode): boolean => {
    return node.metadata?.type === "folder" || node.isBranch === true;
  };

  const onNodeSelect: ITreeViewProps["onNodeSelect"] = ({ element }) => {
    setSelectedNode(element);
    setSelectedIds([element.id as number]);
  };

  const handleUpload = (e: ChangeEvent<HTMLInputElement>) => {
    if (!driverRef.current || !selectedNode || !e.target.files?.[0]) return;

    const file = e.target.files[0];
    const reader = new FileReader();

    reader.onload = async () => {
      const data = new Uint8Array(reader.result as ArrayBuffer);
      const path = getNodePath(selectedNode);
      const targetPath = isFolder(selectedNode)
        ? `${path}/${file.name}`
        : `${path.substring(0, path.lastIndexOf("/"))}/${file.name}`;

      try {
        driverRef.current!.pyodide.FS.writeFile(targetPath, data);
        await refreshFilesystem();
      } catch (err) {
        console.error("Failed to upload file:", err);
      }

      if (uploadRef.current) {
        uploadRef.current.value = "";
      }
    };

    reader.readAsArrayBuffer(file);
  };

  const handleDownload = async () => {
    if (!driverRef.current || !selectedNode) return;

    const path = getNodePath(selectedNode);

    const downloadFile = (filename: string, data: Uint8Array) => {
      const blob = new Blob([data], { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.download = filename;
      link.href = url;
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    };

    if (isFolder(selectedNode)) {
      // Download as zip
      const zip = new JSZip();

      const addToZip = async (zipFolder: JSZip, dirPath: string) => {
        const entries = driverRef.current!.pyodide.FS.readdir(dirPath).filter(
          (e: string) => e !== "." && e !== ".."
        );

        for (const entry of entries) {
          const fullPath = `${dirPath}/${entry}`;
          try {
            const stat = driverRef.current!.pyodide.FS.stat(fullPath);
            if (driverRef.current!.pyodide.FS.isDir(stat.mode)) {
              const subFolder = zipFolder.folder(entry);
              if (subFolder) {
                await addToZip(subFolder, fullPath);
              }
            } else {
              const data = driverRef.current!.pyodide.FS.readFile(fullPath);
              zipFolder.file(entry, data, { binary: true });
            }
          } catch {
            // Skip inaccessible files
          }
        }
      };

      await addToZip(zip, path);
      const data = await zip.generateAsync({ type: "uint8array" });
      downloadFile(`${selectedNode.name}.zip`, data);
    } else {
      // Download single file
      const data = driverRef.current.pyodide.FS.readFile(path);
      downloadFile(selectedNode.name, data);
    }
  };

  const handleNewFile = async () => {
    if (!driverRef.current) return;

    const name = prompt("Enter file name:");
    if (!name) return;

    let targetDir = "/home/pyodide";
    if (selectedNode) {
      targetDir = isFolder(selectedNode)
        ? getNodePath(selectedNode)
        : getNodePath(selectedNode).substring(
            0,
            getNodePath(selectedNode).lastIndexOf("/")
          );
    }

    const fullPath = `${targetDir}/${name}`;

    try {
      driverRef.current.pyodide.FS.writeFile(fullPath, "");
      await refreshFilesystem();
    } catch (err) {
      console.error("Failed to create file:", err);
    }
  };

  const handleNewDirectory = async () => {
    if (!driverRef.current) return;

    const name = prompt("Enter directory name:");
    if (!name) return;

    let targetDir = "/home/pyodide";
    if (selectedNode) {
      targetDir = isFolder(selectedNode)
        ? getNodePath(selectedNode)
        : getNodePath(selectedNode).substring(
            0,
            getNodePath(selectedNode).lastIndexOf("/")
          );
    }

    const fullPath = `${targetDir}/${name}`;

    try {
      driverRef.current.pyodide.FS.mkdir(fullPath);
      await refreshFilesystem();
    } catch (err) {
      console.error("Failed to create directory:", err);
    }
  };

  const handleOpenInEditor = () => {
    if (!driverRef.current || !selectedNode || isFolder(selectedNode)) return;

    const path = getNodePath(selectedNode);
    try {
      const data = driverRef.current.pyodide.FS.readFile(path, {
        encoding: "utf8",
      });
      filesInterface.openFileInEditor(path, data);
    } catch (err) {
      console.error("Failed to open file:", err);
    }
  };

  const handleDelete = async () => {
    if (!driverRef.current || !selectedNode) return;

    const path = getNodePath(selectedNode);
    if (!confirm(`Delete ${selectedNode.name}?`)) return;

    try {
      if (isFolder(selectedNode)) {
        // Recursively delete directory contents
        const deleteRecursive = (dirPath: string) => {
          const entries = driverRef.current!.pyodide.FS.readdir(dirPath).filter(
            (e: string) => e !== "." && e !== ".."
          );

          for (const entry of entries) {
            const fullPath = `${dirPath}/${entry}`;
            const stat = driverRef.current!.pyodide.FS.stat(fullPath);
            if (driverRef.current!.pyodide.FS.isDir(stat.mode)) {
              deleteRecursive(fullPath);
            } else {
              driverRef.current!.pyodide.FS.unlink(fullPath);
            }
          }

          driverRef.current!.pyodide.FS.rmdir(dirPath);
        };

        deleteRecursive(path);
      } else {
        driverRef.current.pyodide.FS.unlink(path);
      }

      await refreshFilesystem();
      setSelectedNode(null);
      setSelectedIds([]);
    } catch (err) {
      console.error("Failed to delete:", err);
      alert(`Failed to delete: ${err}`);
    }
  };

  const nodeRenderer: ITreeViewProps["nodeRenderer"] = ({
    element,
    isExpanded,
    getNodeProps,
    level,
  }) => (
    <div {...getNodeProps()} style={{ paddingLeft: 8 + 16 * (level - 1) }}>
      {isFolder(element) ? (
        <FolderIcon isOpen={isExpanded} />
      ) : (
        <FaRegFile className="icon" />
      )}
      <span className="node-name">{element.name}</span>
    </div>
  );

  return (
    <div className="files-panel" role="region" aria-label="Files Pane">
      <div className="panel-header">
        <div className="toolbar">
          <button onClick={refreshFilesystem} title="Refresh">
            <FaSyncAlt />
            <span>Refresh</span>
          </button>
          <button onClick={() => uploadRef.current?.click()} title="Upload file">
            <FaFileUpload />
            <span>Upload</span>
          </button>
          <button onClick={handleNewFile} title="New file">
            <FaFileAlt />
            <span>New File</span>
          </button>
          <button onClick={handleNewDirectory} title="New directory">
            <FaFolderPlus />
            <span>New Folder</span>
          </button>
          <button
            onClick={handleDownload}
            disabled={!selectedNode}
            title="Download"
          >
            <FaFileDownload />
            <span>Download</span>
          </button>
          <button
            onClick={handleOpenInEditor}
            disabled={!selectedNode || isFolder(selectedNode)}
            title="Open in editor"
          >
            <FaFileCode />
            <span>Open</span>
          </button>
          <button
            onClick={handleDelete}
            disabled={!selectedNode}
            title="Delete"
          >
            <FaTimesCircle />
            <span>Delete</span>
          </button>
        </div>
        <input
          type="file"
          ref={uploadRef}
          onChange={handleUpload}
          style={{ display: "none" }}
        />
      </div>
      <div className="files-tree">
        {treeData.length > 1 && (
          <TreeView
            data={treeData}
            defaultExpandedIds={[1]}
            selectedIds={selectedIds}
            onNodeSelect={onNodeSelect}
            nodeRenderer={nodeRenderer}
            aria-label="Virtual Filesystem"
          />
        )}
        {treeData.length <= 1 && (
          <div className="files-loading">Loading filesystem...</div>
        )}
      </div>
    </div>
  );
}

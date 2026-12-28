import {
  ButtonItem,
  definePlugin,
  PanelSection,
  PanelSectionRow,
  ServerAPI,
  staticClasses,
  TextField,
} from "decky-frontend-lib";
import { useEffect, useState, VFC } from "react";
import { FaGlobe } from "react-icons/fa";

type SiteInfo = { name: string; path: string; url: string };
type ServerInfo = {
  success: boolean;
  host?: string;
  port?: number;
  url?: string;
  root?: string;
  service?: string;
  error?: string;
};

type UpdateInfo = {
  success: boolean;
  current?: string;
  latest?: string;
  tag?: string;
  update_available?: boolean;
  asset_url?: string | null;
  error?: string;
  message?: string;
  updated?: boolean;
  version?: string;
};

const Content: VFC<{ serverAPI: ServerAPI }> = ({ serverAPI }) => {
  const [info, setInfo] = useState<ServerInfo | null>(null);
  const [sites, setSites] = useState<SiteInfo[]>([]);
  const [newSite, setNewSite] = useState("");
  const [status, setStatus] = useState("");
  const [version, setVersion] = useState("");
  const [update, setUpdate] = useState<UpdateInfo | null>(null);
  const [updateStatus, setUpdateStatus] = useState("");

  const refresh = async () => {
    const infoRes = await serverAPI.callPluginMethod<{}, ServerInfo>("get_server_info", {});
    if (infoRes.success) setInfo(infoRes.result as ServerInfo);
    const sitesRes = await serverAPI.callPluginMethod<{}, { success: boolean; sites?: SiteInfo[] }>("list_sites", {});
    if (sitesRes.success && (sitesRes.result as any)?.sites) {
      setSites((sitesRes.result as any).sites as SiteInfo[]);
    }
    const verRes = await serverAPI.callPluginMethod<{}, { success: boolean; version?: string }>("get_version", {});
    if (verRes.success && (verRes.result as any)?.version) {
      setVersion((verRes.result as any).version);
    }
  };

  const installServer = async () => {
    setStatus("Installing/starting server...");
    try {
      const res = await serverAPI.callPluginMethod<{}, any>("install_server", {});
      const r = (res?.success ? res.result : res) as any;
      if (r?.success) {
        setInfo(r as ServerInfo);
        setStatus(r.service_error ? `Server started (service warning: ${r.service_error})` : "Server installed/started");
        await refresh();
      } else {
        setStatus(r?.error || (res?.success === false ? "Failed to install/start server" : "Failed to install/start server"));
      }
    } catch (e: any) {
      setStatus(`Failed to install/start server: ${e?.message || e || "unknown error"}`);
    }
  };

  const startServer = async () => {
    setStatus("Starting server...");
    try {
      const res = await serverAPI.callPluginMethod<{}, any>("start_server", {});
      const r = (res?.success ? res.result : res) as any;
      if (r?.success) {
        setInfo(r as ServerInfo);
        setStatus(r.service_error ? `Server start attempted (service warning: ${r.service_error})` : "Server started");
        await refresh();
      } else {
        setStatus(r?.error || "Failed to start server");
      }
    } catch (e: any) {
      setStatus(`Failed to start server: ${e?.message || e || "unknown error"}`);
    }
  };

  const checkUpdate = async () => {
    setUpdateStatus("Checking for updates...");
    try {
      const res = await serverAPI.callPluginMethod<{}, any>("check_update", {});
      const r = (res?.success ? res.result : res) as UpdateInfo;
      if (r && typeof r === "object") {
        setUpdate(r);
        if (r.success === false) setUpdateStatus(r.error || "Update check failed");
        else if (r.update_available) setUpdateStatus(`Update available: ${r.latest}`);
        else setUpdateStatus(`Up to date (${r.current || version || "unknown"})`);
      } else {
        setUpdateStatus("Update check failed (no response)");
      }
    } catch (e: any) {
      setUpdateStatus(`Update check failed: ${e?.message || e || "unknown error"}`);
    }
  };

  const doUpdate = async () => {
    setUpdateStatus("Installing update...");
    try {
      const res = await serverAPI.callPluginMethod<{}, any>("do_update", {});
      const r = (res?.success ? res.result : res) as any;
      if (r?.success && r?.updated) {
        setUpdateStatus(`Updated to ${r.version || "latest"}. Restarting plugin loader...`);
      } else if (r?.success) {
        setUpdateStatus(r?.message || "Already up to date");
      } else {
        setUpdateStatus(r?.error || "Update failed");
      }
    } catch (e: any) {
      setUpdateStatus(`Update failed: ${e?.message || e || "unknown error"}`);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const createSite = async () => {
    const name = newSite.trim();
    if (!name) return;
    setStatus("Creating...");
    const res = await serverAPI.callPluginMethod<{ name: string }, any>("create_site", { name });
    if (res.success && (res.result as any)?.success) {
      setStatus(`Created ${name}`);
      setNewSite("");
      await refresh();
    } else {
      setStatus((res.result as any)?.error || "Failed to create site");
    }
  };

  const deleteSite = async (name: string) => {
    setStatus(`Deleting ${name}...`);
    const res = await serverAPI.callPluginMethod<{ name: string }, any>("delete_site", { name });
    if (res.success && (res.result as any)?.success) {
      setStatus(`Deleted ${name}`);
      await refresh();
    } else {
      setStatus((res.result as any)?.error || "Failed to delete site");
    }
  };

  return (
    <div>
      <PanelSection title="Server">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", lineHeight: "1.4" }}>
            <div><b>URL:</b> {info?.url || "(loading...)"}</div>
            <div><b>Root:</b> {info?.root || ""}</div>
            <div style={{ opacity: 0.8, marginTop: "6px" }}>
              Each folder under the sites root is served as a subfolder. Other plugins can install web data via the plugin API.
            </div>
          </div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={installServer}>Install Server/Service</ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={startServer}>Start Server</ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={refresh}>Refresh</ButtonItem>
        </PanelSectionRow>
        {status ? (
          <PanelSectionRow>
            <div style={{ fontSize: "12px", opacity: 0.9 }}>{status}</div>
          </PanelSectionRow>
        ) : null}
      </PanelSection>

      <PanelSection title="Updates">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", lineHeight: "1.4" }}>
            <div><b>Installed version:</b> {version || "(unknown)"}</div>
            {update?.latest ? <div><b>Latest:</b> {update.latest}</div> : null}
          </div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={checkUpdate}>Check for Updates</ButtonItem>
        </PanelSectionRow>
        {update?.update_available ? (
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={doUpdate}>Install Update</ButtonItem>
          </PanelSectionRow>
        ) : null}
        {updateStatus ? (
          <PanelSectionRow>
            <div style={{ fontSize: "12px", opacity: 0.9 }}>{updateStatus}</div>
          </PanelSectionRow>
        ) : null}
      </PanelSection>

      <PanelSection title="Create Site">
        <PanelSectionRow>
          <TextField
            label="Folder name"
            value={newSite}
            onChange={(e) => setNewSite(e?.target?.value ?? "")}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={createSite}>Create Site Folder</ButtonItem>
        </PanelSectionRow>
        {status ? (
          <PanelSectionRow>
            <div style={{ fontSize: "12px", opacity: 0.9 }}>{status}</div>
          </PanelSectionRow>
        ) : null}
      </PanelSection>

      <PanelSection title={`Sites (${sites.length})`}>
        {sites.length === 0 ? (
          <PanelSectionRow>
            <div style={{ fontSize: "12px", opacity: 0.8 }}>No sites yet.</div>
          </PanelSectionRow>
        ) : (
          sites.map((site) => (
            <PanelSectionRow key={site.name}>
              <div style={{ fontSize: "12px", lineHeight: "1.4" }}>
                <div><b>{site.name}</b></div>
                <div style={{ opacity: 0.8, wordBreak: "break-all" }}>{site.url}</div>
              </div>
              <ButtonItem layout="below" onClick={() => deleteSite(site.name)}>
                Delete
              </ButtonItem>
            </PanelSectionRow>
          ))
        )}
      </PanelSection>
    </div>
  );
};

export default definePlugin((serverApi: ServerAPI) => {
  return {
    title: <div className={staticClasses.Title}>Web Server</div>,
    content: <Content serverAPI={serverApi} />,
    icon: <FaGlobe />,
  };
});

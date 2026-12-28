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

const Content: VFC<{ serverAPI: ServerAPI }> = ({ serverAPI }) => {
  const [info, setInfo] = useState<ServerInfo | null>(null);
  const [sites, setSites] = useState<SiteInfo[]>([]);
  const [newSite, setNewSite] = useState("");
  const [status, setStatus] = useState("");

  const refresh = async () => {
    const infoRes = await serverAPI.callPluginMethod<{}, ServerInfo>("get_server_info", {});
    if (infoRes.success) setInfo(infoRes.result as ServerInfo);
    const sitesRes = await serverAPI.callPluginMethod<{}, { success: boolean; sites?: SiteInfo[] }>("list_sites", {});
    if (sitesRes.success && (sitesRes.result as any)?.sites) {
      setSites((sitesRes.result as any).sites as SiteInfo[]);
    }
  };

  const installServer = async () => {
    setStatus("Installing/starting server...");
    const res = await serverAPI.callPluginMethod<{}, any>("install_server", {});
    if (res.success && (res.result as any)?.success) {
      const r = res.result as any;
      setInfo(r as ServerInfo);
      setStatus(r.service_error ? `Server started (service warning: ${r.service_error})` : "Server installed/started");
      await refresh();
    } else {
      setStatus((res.result as any)?.error || "Failed to install/start server");
    }
  };

  const startServer = async () => {
    setStatus("Starting server...");
    const res = await serverAPI.callPluginMethod<{}, any>("start_server", {});
    if (res.success && (res.result as any)?.success) {
      const r = res.result as any;
      setInfo(r as ServerInfo);
      setStatus(r.service_error ? `Server start attempted (service warning: ${r.service_error})` : "Server started");
      await refresh();
    } else {
      setStatus((res.result as any)?.error || "Failed to start server");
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
          <ButtonItem layout="below" onClick={installServer}>Install / Start Server</ButtonItem>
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

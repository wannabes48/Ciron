import { lazy, Suspense, useEffect } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { startLive, stopLive } from "./lib/live";
import { syncQueue } from "./lib/offline";
import Layout, { NAV } from "./components/Layout";
import { Toasts } from "./components/ui";
import { useAuth } from "./lib/auth";
import { Login, Register } from "./pages/Auth";
import { subdomainFromHost } from "./lib/api";
import Contact from "./site/Contact";
import Landing from "./site/Home";
import Legal from "./site/Legal";
import Pricing from "./site/Pricing";
import SiteLayout from "./site/SiteLayout";

// Screens load on demand so the till and the website open fast on slow connections.
const Customers = lazy(() => import("./pages/Customers"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Expenses = lazy(() => import("./pages/Expenses"));
const Inventory = lazy(() => import("./pages/Inventory"));
const Orders = lazy(() => import("./pages/Orders"));
const Platform = lazy(() => import("./pages/Platform"));
const POS = lazy(() => import("./pages/POS"));
const Products = lazy(() => import("./pages/Products"));
const Purchases = lazy(() => import("./pages/Purchases"));
const Reports = lazy(() => import("./pages/Reports"));
const Sales = lazy(() => import("./pages/Sales"));
const Settings = lazy(() => import("./pages/Settings"));
const Suppliers = lazy(() => import("./pages/Suppliers"));
const Users = lazy(() => import("./pages/Users"));

function Guard({ perm, children }) {
  const { can } = useAuth();
  return can(perm) ? children : <div className="p-10 text-center text-slate-500">You don’t have access to this page.</div>;
}

function Home() {
  const { can } = useAuth();
  if (can("dashboard.view")) return <Dashboard />;
  const first = NAV.find((n) => can(n.perm));
  return <Navigate to={first?.to || "/pos"} replace />;
}

export default function App() {
  const { session } = useAuth();
  const signedIn = Boolean(session?.access);
  useEffect(() => {
    if (!signedIn) { stopLive(); return undefined; }
    startLive();
    // Sales rung up while offline are sent as soon as the connection is back.
    const sync = () => syncQueue().catch(() => {});
    sync();
    window.addEventListener("online", sync);
    const t = setInterval(sync, 30000);
    return () => { window.removeEventListener("online", sync); clearInterval(t); };
  }, [signedIn]);
  // On a shop's own subdomain (mamanjeri.ciron.co.ke) the root is that shop's sign-in, not the marketing site.
  const onShopDomain = Boolean(subdomainFromHost());
  return (
    <>
      <Toasts />
      <Suspense fallback={<div className="grid h-full place-items-center text-sm text-slate-400">Loading…</div>}>
      <Routes>
        {/* Public website, reachable signed in or out */}
        <Route element={<SiteLayout />}>
          {!session && !onShopDomain && <Route index element={<Landing />} />}
          <Route path="pricing" element={<Pricing />} />
          <Route path="contact" element={<Contact />} />
          <Route path="legal" element={<Navigate to="/legal/terms" replace />} />
          <Route path="legal/:doc" element={<Legal />} />
        </Route>

        {session?.platform ? (
          <Route path="*" element={<Platform />} />
        ) : !session ? (
          <>
            {onShopDomain && <Route index element={<Login />} />}
            <Route path="/login" element={<Login />} />
            <Route path="/platform/login" element={<Login platform />} />
            <Route path="/register" element={<Register />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </>
        ) : (
          <>
            <Route path="/login" element={<Navigate to="/" replace />} />
            <Route path="/register" element={<Navigate to="/" replace />} />
            <Route path="/pos" element={<Guard perm="pos.sell"><POS /></Guard>} />
            <Route element={<Layout />}>
              <Route index element={<Home />} />
              <Route path="sales" element={<Guard perm="sales.view"><Sales /></Guard>} />
              <Route path="orders" element={<Guard perm="orders.view"><Orders /></Guard>} />
              <Route path="products" element={<Guard perm="products.view"><Products /></Guard>} />
              <Route path="inventory" element={<Guard perm="stock.view"><Inventory /></Guard>} />
              <Route path="customers" element={<Guard perm="customers.view"><Customers /></Guard>} />
              <Route path="suppliers" element={<Guard perm="suppliers.view"><Suppliers /></Guard>} />
              <Route path="purchases" element={<Guard perm="purchases.view"><Purchases /></Guard>} />
              <Route path="expenses" element={<Guard perm="expenses.view"><Expenses /></Guard>} />
              <Route path="reports" element={<Guard perm="reports.view"><Reports /></Guard>} />
              <Route path="users" element={<Guard perm="users.manage"><Users /></Guard>} />
              <Route path="settings" element={<Guard perm="settings.manage"><Settings /></Guard>} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </>
        )}
      </Routes>
      </Suspense>
    </>
  );
}

import { Route, Routes } from "react-router-dom";
import CustomerApp from "./pages/CustomerApp";
import AdminConsole from "./pages/AdminConsole";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<CustomerApp />} />
      <Route path="/admin" element={<AdminConsole />} />
      <Route path="*" element={<CustomerApp />} />
    </Routes>
  );
}

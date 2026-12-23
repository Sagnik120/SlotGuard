import { Route, Routes } from 'react-router-dom';
import { Shell } from './components/Shell';
import { ToastProvider } from './components/Toast';
import { WaitingRoomHost } from './components/WaitingRoom';
import { AuthProvider } from './lib/auth';
import AdminBookings from './pages/admin/Bookings';
import Conflicts from './pages/admin/Conflicts';
import Control from './pages/admin/Control';
import Events from './pages/admin/Events';
import RaceLab from './pages/admin/RaceLab';
import Overview from './pages/admin/Overview';
import People from './pages/admin/People';
import Performance from './pages/admin/Performance';
import AdminSpaces from './pages/admin/Spaces';
import Dashboard from './pages/app/Dashboard';
import Inbox from './pages/app/Inbox';
import MyBookings from './pages/app/MyBookings';
import Profile from './pages/app/Profile';
import SpaceDetail from './pages/app/SpaceDetail';
import Spaces from './pages/app/Spaces';
import { Login, Register } from './pages/Auth';
import Landing from './pages/Landing';
import NotFound from './pages/NotFound';

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <WaitingRoomHost />
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/app" element={<Shell />}>
            <Route index element={<Dashboard />} />
            <Route path="spaces" element={<Spaces />} />
            <Route path="spaces/:id" element={<SpaceDetail />} />
            <Route path="bookings" element={<MyBookings />} />
            <Route path="inbox" element={<Inbox />} />
            <Route path="profile" element={<Profile />} />
          </Route>
          <Route path="/admin" element={<Shell admin />}>
            <Route index element={<Overview />} />
            <Route path="control" element={<Control />} />
            <Route path="lab" element={<RaceLab />} />
            <Route path="performance" element={<Performance />} />
            <Route path="conflicts" element={<Conflicts />} />
            <Route path="bookings" element={<AdminBookings />} />
            <Route path="spaces" element={<AdminSpaces />} />
            <Route path="events" element={<Events />} />
            <Route path="people" element={<People />} />
          </Route>
          <Route path="*" element={<NotFound />} />
        </Routes>
      </ToastProvider>
    </AuthProvider>
  );
}

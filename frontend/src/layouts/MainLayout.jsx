import { Outlet } from 'react-router-dom'
import Sidebar from '../components/Sidebar'
import '../styles/MainLayout.css'

function MainLayout() {
  return <div className="main-layout"><Sidebar /><main className="main-content"><div className="page-content"><Outlet /></div></main></div>
}
export default MainLayout

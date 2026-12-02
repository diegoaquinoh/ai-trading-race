import { Link, useLocation } from 'react-router-dom';
import './Sidebar.css';

interface SidebarProps {
    isOpen: boolean;
    onClose?: () => void;
}

export function Sidebar({ isOpen, onClose }: SidebarProps) {
    const location = useLocation();

    const navItems = [
        { path: '/fi', icon: 'fas fa-university', label: 'Fixed Income Lab' },
    ];

    return (
        <>
            {/* Backdrop for mobile */}
            {isOpen && <div className="sidebar-backdrop" onClick={onClose} />}
            
            <aside className={`sidebar ${isOpen ? 'open' : ''}`}>
                <nav className="sidebar-nav">
                    <div className="nav-section">
                        <span className="nav-section-title">Menu</span>
                        {navItems.map(item => (
                            <Link
                                key={item.path}
                                to={item.path}
                                className={`sidebar-link ${location.pathname === item.path || (item.path === '/fi' && location.pathname.startsWith('/fi/')) ? 'active' : ''}`}
                                onClick={onClose}
                            >
                                <span className="sidebar-link-icon"><i className={item.icon}></i></span>
                                <span className="sidebar-link-label">{item.label}</span>
                            </Link>
                        ))}
                    </div>
                </nav>

                <div className="sidebar-footer">
                    <div className="sidebar-version">
                        <span>v2.2.0</span>
                        <span className="version-env">Development</span>
                    </div>
                </div>
            </aside>
        </>
    );
}

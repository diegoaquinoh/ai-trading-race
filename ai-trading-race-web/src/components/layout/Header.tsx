import { Link, useLocation } from 'react-router-dom';
import './Header.css';

interface HeaderProps {
    onToggleSidebar?: () => void;
    sidebarOpen?: boolean;
}

export function Header({ onToggleSidebar, sidebarOpen }: HeaderProps) {
    const location = useLocation();

    return (
        <header className="header">
            <div className="header-left">
                {onToggleSidebar && (
                    <button 
                        className="sidebar-toggle"
                        onClick={onToggleSidebar}
                        aria-label={sidebarOpen ? 'Close sidebar' : 'Open sidebar'}
                    >
                        <span className="hamburger-icon">
                            <span></span>
                            <span></span>
                            <span></span>
                        </span>
                    </button>
                )}
                <Link to="/fi" className="header-logo">
                    <span className="logo-icon"><i className="fas fa-university"></i></span>
                    <span className="logo-text">Fixed Income Research Lab</span>
                </Link>
            </div>

            <nav className="header-nav">
                <Link
                    to="/fi"
                    className={`nav-link ${location.pathname === '/fi' || location.pathname.startsWith('/fi/') ? 'active' : ''}`}
                >
                    Fixed Income
                </Link>
            </nav>

            <div className="header-right">
                <div className="header-status">
                    <span className="status-dot"></span>
                    <span className="status-text">Live</span>
                </div>
            </div>
        </header>
    );
}

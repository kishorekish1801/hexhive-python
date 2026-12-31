import React, { Suspense, lazy } from 'react';
import { Routes, Route, useLocation, useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import Navbar from './components/Navbar';
import Footer from './components/Footer';
import ScrollToTop from './components/ScrollToTop';
import PrivateRoute from './components/PrivateRoute';
import ProtectedModuleLoader from './components/ProtectedModuleLoader';
import WorkspaceLayout from './components/WorkspaceLayout';

// Lazy Load Pages for Performance Optimization
const Home = lazy(() => import('./pages/Home'));
const Programs = lazy(() => import('./pages/Programs'));
const Register = lazy(() => import('./pages/Register'));
const Login = lazy(() => import('./pages/Login'));
const Inventory = lazy(() => import('./pages/Inventory'));
const VerifyCertificate = lazy(() => import('./pages/VerifyCertificate'));
const NotFound = lazy(() => import('./pages/NotFound'));
const BecomeInstructor = lazy(() => import('./pages/business/BecomeInstructor'));
const HireFromHexhive = lazy(() => import('./pages/business/HireFromHexhive'));
const WhatWeDo = lazy(() => import('./pages/business/WhatWeDo'));
const WhyHexhive = lazy(() => import('./pages/business/WhyHexhive'));
const Legal = lazy(() => import('./pages/Legal'));

// Force refresh


const PageLoader = () => (
  <motion.div
    className="flex justify-center items-center h-[60vh]"
    initial={{ opacity: 0 }}
    animate={{ opacity: 1 }}
    exit={{ opacity: 0 }}
  >
    <div className="relative">
      {/* Outer ring */}
      <motion.div
        className="w-20 h-20 rounded-full border-4 border-accent/20"
        animate={{ rotate: 360 }}
        transition={{ duration: 2, repeat: Infinity, ease: 'linear' }}
      />
      {/* Inner ring */}
      <motion.div
        className="absolute inset-2 rounded-full border-4 border-transparent border-t-accent"
        animate={{ rotate: -360 }}
        transition={{ duration: 1.5, repeat: Infinity, ease: 'linear' }}
      />
      {/* Pulse center */}
      <motion.div
        className="absolute inset-6 rounded-full bg-accent/20"
        animate={{ scale: [1, 1.2, 1] }}
        transition={{ duration: 1, repeat: Infinity, ease: 'easeInOut' }}
      />
    </div>
  </motion.div>
);

// Page transition variants - Responsive Performance Optimization
const getPageVariants = (isMobile) => ({
  initial: {
    opacity: 0,
    y: isMobile ? 0 : 20, // No layout shift on mobile
    scale: isMobile ? 1 : 0.98, // No scale on mobile
    filter: isMobile ? 'none' : 'blur(10px)', // No expensive blur on mobile
  },
  in: {
    opacity: 1,
    y: 0,
    scale: 1,
    filter: 'blur(0px)',
  },
  out: {
    opacity: 0,
    y: isMobile ? 0 : -20,
    scale: isMobile ? 1 : 1.02,
    filter: isMobile ? 'none' : 'blur(10px)',
  },
});

const pageTransition = {
  type: 'spring',
  stiffness: 300,
  damping: 30,
  mass: 0.8,
};

// Animated page wrapper component
const AnimatedPage = ({ children }) => {
  const isMobile = typeof window !== 'undefined' ? window.matchMedia('(max-width: 768px)').matches : false;

  return (
    <motion.div
      initial="initial"
      animate="in"
      exit="out"
      variants={getPageVariants(isMobile)}
      transition={isMobile ? { duration: 0.3 } : pageTransition}
      style={{ willChange: 'opacity, transform' }}
      className="page-transition-wrapper"
    >
      {children}
    </motion.div>
  );
};

function App() {
  const location = useLocation();
  const navigate = useNavigate();
  const inWorkspace = ["/workspace","/inventory","/invoice","/certificate"].includes(location.pathname.replace(/\/$/, ""));

  return (
    <div className="App flex flex-col min-h-screen">
      <ScrollToTop />

      {/* Premium Navbar */}
      {!inWorkspace && <Navbar />}

      {/* Main Content with Page Transitions */}
      <AnimatePresence mode="wait">
        <Suspense fallback={<PageLoader />}>
          <Routes location={location} key={location.pathname}>
            {/* Main Routes */}
            <Route
              path="/"
              element={
                <AnimatedPage>
                  <Home />
                </AnimatedPage>
              }
            />
            <Route
              path="/programs"
              element={
                <AnimatedPage>
                  <Programs />
                </AnimatedPage>
              }
            />
            <Route
              path="/register"
              element={
                <AnimatedPage>
                  <Register />
                </AnimatedPage>
              }
            />
            <Route
              path="/login"
              element={
                <AnimatedPage>
                  <Login />
                </AnimatedPage>
              }
            />
            <Route path="/verify-certificate" element={<VerifyCertificate/>}/>
            <Route path="/workspace" element={<PrivateRoute><WorkspaceLayout><ProtectedModuleLoader moduleName="business" label="Business inventory" componentProps={{requestedSection:new URLSearchParams(location.search).get("section"),onNavigate:section=>navigate("/workspace?section="+section)}}/></WorkspaceLayout></PrivateRoute>}/>
            {/* PROTECTED ROUTES (JS modules served by backend only when admin is logged in) */}
            <Route
              path="/certificate"
              element={
                <PrivateRoute>
                  <WorkspaceLayout>
                    <ProtectedModuleLoader moduleName="certificate" label="Certificate Generator" />
                  </WorkspaceLayout>
                </PrivateRoute>
              }
            />
            <Route
              path="/invoice"
              element={
                <PrivateRoute>
                  <WorkspaceLayout>
                    <ProtectedModuleLoader moduleName="invoice" label="Invoice Generator" />
                  </WorkspaceLayout>
                </PrivateRoute>
              }
            />
            <Route
              path="/inventory"
              element={
                <PrivateRoute>
                  <WorkspaceLayout>
                    <Inventory />
                  </WorkspaceLayout>
                </PrivateRoute>
              }
            />
            <Route
              path="/business/become-instructor"
              element={
                <AnimatedPage>
                  <BecomeInstructor />
                </AnimatedPage>
              }
            />
            <Route
              path="/business/hire"
              element={
                <AnimatedPage>
                  <HireFromHexhive />
                </AnimatedPage>
              }
            />
            <Route
              path="/business/what-we-do"
              element={
                <AnimatedPage>
                  <WhatWeDo />
                </AnimatedPage>
              }
            />
            <Route
              path="/business/why-hexhive"
              element={
                <AnimatedPage>
                  <WhyHexhive />
                </AnimatedPage>
              }
            />
            <Route
              path="/legal"
              element={
                <AnimatedPage>
                  <Legal />
                </AnimatedPage>
              }
            />

            {/* 404 Page with Animation */}
            <Route
              path="*"
              element={
                <AnimatedPage>
                  <NotFound />
                </AnimatedPage>
              }
            />
          </Routes>
        </Suspense>
      </AnimatePresence>

      {/* Footer */}
      {!inWorkspace && <Footer />}
    </div>
  );
}

export default App;
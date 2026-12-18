# Sections

This file defines all sections, their ordering, impact levels, and descriptions.
The section ID (in parentheses) is the filename prefix used to group rules.

---

## 1. Eliminating Waterfalls (async)

**Impact:** CRITICAL  
**Description:** Each sequential await adds a full network round trip. Removing waterfalls gives the largest gains.

## 2. Bundle Size Optimization (bundle)

**Impact:** CRITICAL  
**Description:** Reducing initial bundle size improves Time to Interactive and Largest Contentful Paint.

## 3. Server-Side Performance (server)

**Impact:** HIGH  
**Description:** Optimizing server-side rendering and data fetching eliminates server-side waterfalls and reduces response times.

## 4. Client-Side Data Fetching (client)

**Impact:** MEDIUM-HIGH  
**Description:** Automatic deduplication and efficient data fetching patterns reduce redundant network requests.

## 5. Re-render Optimization (rerender)

**Impact:** MEDIUM  
**Description:** Fewer re-renders mean less wasted computation and a more responsive UI.

## 6. Rendering Performance (rendering)

**Impact:** MEDIUM  
**Description:** Cheaper rendering reduces the work the browser does.

## 7. JavaScript Performance (js)

**Impact:** LOW-MEDIUM  
**Description:** Small optimizations in hot paths add up.

## 8. Advanced Patterns (advanced)

**Impact:** LOW  
**Description:** Patterns for specific cases that need careful implementation.

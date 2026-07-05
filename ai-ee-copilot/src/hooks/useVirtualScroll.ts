/**
 * Lightweight virtual scroll hook for the chat message list.
 * Avoids rendering hundreds of messages in the DOM.
 */
import { useRef, useState, useCallback, useEffect } from 'react'

interface UseVirtualScrollOptions {
  itemCount: number
  itemHeight: number       // Estimated height per item in pixels
  overscan?: number        // Extra items to render above/below viewport
  containerHeight: number  // Viewport height
}

interface VirtualScrollResult {
  startIndex: number
  endIndex: number
  totalHeight: number
  offsetY: number
  containerRef: React.RefObject<HTMLDivElement | null>
  handleScroll: () => void
  scrollToBottom: () => void
  scrollToIndex: (index: number) => void
}

export function useVirtualScroll({
  itemCount,
  itemHeight,
  overscan = 5,
  containerHeight,
}: UseVirtualScrollOptions): VirtualScrollResult {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const [scrollTop, setScrollTop] = useState(0)

  const totalHeight = itemCount * itemHeight

  const startIndex = Math.max(0, Math.floor(scrollTop / itemHeight) - overscan)
  const endIndex = Math.min(
    itemCount - 1,
    Math.ceil((scrollTop + containerHeight) / itemHeight) + overscan
  )
  const offsetY = startIndex * itemHeight

  const handleScroll = useCallback(() => {
    if (containerRef.current) {
      setScrollTop(containerRef.current.scrollTop)
    }
  }, [])

  const scrollToBottom = useCallback(() => {
    if (containerRef.current) {
      containerRef.current.scrollTop = containerRef.current.scrollHeight
    }
  }, [])

  const scrollToIndex = useCallback(
    (index: number) => {
      if (containerRef.current) {
        containerRef.current.scrollTop = index * itemHeight
      }
    },
    [itemHeight]
  )

  return {
    startIndex,
    endIndex,
    totalHeight,
    offsetY,
    containerRef,
    handleScroll,
    scrollToBottom,
    scrollToIndex,
  }
}

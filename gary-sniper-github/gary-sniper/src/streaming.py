"""
Advanced streaming features for Solana memecoin sniper bot:
- ShredStream / SlotStream for sub-slot data feeds
- Streaming logs for real-time tracking
- Priority fee optimization
"""
import asyncio
import websockets
import websockets.exceptions
import json
import logging
from solders.pubkey import Pubkey
from src.config import Config

class StreamingService:
    def __init__(self):
        self.shredstream_ws = None
        self.slotstream_ws = None
        self.is_running = False
        
    async def connect_shredstream(self):
        """Connect to ShredStream for sub-slot data feeds."""
        if not Config.SHREDSTREAM_URL or Config.SHREDSTREAM_URL.strip() == "":
            logging.debug("[STREAMING] ShredStream URL not configured, skipping")
            return False
            
        try:
            self.shredstream_ws = await asyncio.wait_for(
                websockets.connect(Config.SHREDSTREAM_URL, max_size=10000000),
                timeout=10.0
            )
            print(f"[STREAMING] Connected to ShredStream: {Config.SHREDSTREAM_URL}")
            
            # Send subscription message
            subscribe_msg = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "shred_subscribe",
                "params": []
            }
            await self.shredstream_ws.send(json.dumps(subscribe_msg))
            return True
        except asyncio.TimeoutError:
            print(f"[STREAMING] ShredStream connection timeout: {Config.SHREDSTREAM_URL}")
            return False
        except Exception as e:
            print(f"[STREAMING] Failed to connect to ShredStream: {e}")
            return False
    
    async def connect_slotstream(self):
        """Connect to SlotStream for slot-level data feeds."""
        if not Config.SLOTSTREAM_URL or Config.SLOTSTREAM_URL.strip() == "":
            logging.debug("[STREAMING] SlotStream URL not configured, skipping")
            return False
            
        try:
            self.slotstream_ws = await asyncio.wait_for(
                websockets.connect(Config.SLOTSTREAM_URL, max_size=10000000),
                timeout=10.0
            )
            print(f"[STREAMING] Connected to SlotStream: {Config.SLOTSTREAM_URL}")
            
            # Send subscription message for slots
            subscribe_msg = {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "slot_subscribe",
                "params": []
            }
            await self.slotstream_ws.send(json.dumps(subscribe_msg))
            return True
        except asyncio.TimeoutError:
            print(f"[STREAMING] SlotStream connection timeout: {Config.SLOTSTREAM_URL}")
            return False
        except Exception as e:
            print(f"[STREAMING] Failed to connect to SlotStream: {e}")
            return False
    
    async def start_streaming(self, callback):
        """Start streaming services and process incoming data."""
        self.is_running = True
        
        # Connect to streams
        shred_connected = await self.connect_shredstream()
        slot_connected = await self.connect_slotstream()
        
        if not shred_connected and not slot_connected:
            print("[STREAMING] No streaming services connected, falling back to polling")
            return
        
        print("[STREAMING] Streaming services started")
        
        # Process messages from both streams
        while self.is_running:
            try:
                # Handle messages from both connections
                tasks = []
                if self.shredstream_ws:
                    tasks.append(self._handle_shredstream_message(callback))
                if self.slotstream_ws:
                    tasks.append(self._handle_slotstream_message(callback))
                
                if tasks:
                    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for task in pending:
                        task.cancel()
                else:
                    await asyncio.sleep(0.1)  # Small delay to prevent busy waiting
            except Exception as e:
                print(f"[STREAMING] Error in streaming loop: {e}")
                await asyncio.sleep(1)
    
    async def _handle_shredstream_message(self, callback):
        """Handle incoming messages from ShredStream."""
        try:
            message = await asyncio.wait_for(self.shredstream_ws.recv(), timeout=1.0)
            data = json.loads(message)
            
            # Process shred data - this would contain sub-slot information
            if 'result' in data and 'shred' in data['result']:
                shred_data = data['result']['shred']
                await self._process_shred_data(shred_data, callback)
        except asyncio.TimeoutError:
            pass  # Normal timeout, continue loop
        except websockets.exceptions.ConnectionClosed:
            print("[STREAMING] ShredStream connection closed")
            self.shredstream_ws = None
        except Exception as e:
            print(f"[STREAMING] Error handling ShredStream message: {e}")
    
    async def _handle_slotstream_message(self, callback):
        """Handle incoming messages from SlotStream."""
        try:
            message = await asyncio.wait_for(self.slotstream_ws.recv(), timeout=1.0)
            data = json.loads(message)
            
            # Process slot data
            if 'result' in data and 'slot' in data['result']:
                slot_data = data['result']['slot']
                await self._process_slot_data(slot_data, callback)
        except asyncio.TimeoutError:
            pass  # Normal timeout, continue loop
        except websockets.exceptions.ConnectionClosed:
            print("[STREAMING] SlotStream connection closed")
            self.slotstream_ws = None
        except Exception as e:
            print(f"[STREAMING] Error handling SlotStream message: {e}")
    
    async def _process_shred_data(self, shred_data, callback):
        """Process incoming shred data for early detection."""
        # This would contain sub-slot transaction data for early detection
        print(f"[SHRED DATA] Received shred data: {shred_data.get('slot', 'unknown')}:{shred_data.get('index', 'unknown')}")
        
        # In a real implementation, this would analyze the shred data for
        # early signs of token creation/mints before they appear in blocks
    
    async def _process_slot_data(self, slot_data, callback):
        """Process incoming slot data."""
        slot_num = slot_data.get('slot', 0)
        parent_slot = slot_data.get('parent', 0)
        
        print(f"[SLOT DATA] New slot: {slot_num}, parent: {parent_slot}")
        
        # This could trigger slot-based activities
        # In a real implementation, this would be used for timing-sensitive operations
    
    async def stop_streaming(self):
        """Stop streaming services."""
        self.is_running = False
        if self.shredstream_ws:
            await self.shredstream_ws.close()
        if self.slotstream_ws:
            await self.slotstream_ws.close()
        print("[STREAMING] Streaming services stopped")


# Global streaming service instance
streaming_service = StreamingService()


async def start_advanced_streaming(callback):
    """Start the advanced streaming service."""
    await streaming_service.start_streaming(callback)
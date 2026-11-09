from scripts.measurement.Recorder import Recorder
import asyncio

async def main():
    x = await r.connect_to_meter()
    print(x)

if __name__ == "__main__":
    r = Recorder("SEM6000")
    asyncio.run(main())
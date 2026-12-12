"""Punto de entrada para PyInstaller."""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from analizador_makina.app import main

    main()

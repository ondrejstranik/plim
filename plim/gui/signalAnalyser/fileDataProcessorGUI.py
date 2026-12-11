'''
Load/Save/Export panel for the offline signal analyser, paired with a FileDataProcessor device
'''
#%%
from pathlib import Path
import logging

from qtpy.QtWidgets import QFileDialog, QWidget, QVBoxLayout, QLabel, QPushButton, QInputDialog
import pyqtgraph.exporters

from viscope.gui.baseGUI import BaseGUI

logger = logging.getLogger(__name__)


class FileDataProcessorGUI(BaseGUI):
    ''' Load/Save/Export panel paired 1:1 with a FileDataProcessor device, the same
    way SCameraFromFileGUI is paired with SCameraFromFile. Replaces SaveDataGUI for
    this app - device.fileData already *is* the persistent FileData instance, so
    there is no need to wrap device attributes into a fresh one on every save. '''

    DEFAULT = {'nameGUI': 'Data'}

    def __init__(self, viscope, **kwargs):
        ''' initialise the class '''
        super().__init__(viscope, **kwargs)

        self.folder = None
        self.fileMainName = None
        self.ptGui = None
        self.spotViewerGui = None

        FileDataProcessorGUI.__setWidget(self)

    def __setWidget(self):
        ''' prepare the gui '''

        self.fileLabel = QLabel('')

        loadBtn = QPushButton('Load')
        loadBtn.clicked.connect(self.selectAndLoad)

        importSprBtn = QPushButton('Import SPR (xlsx)')
        importSprBtn.clicked.connect(self.importSpr)

        saveBtn = QPushButton('Save')
        saveBtn.clicked.connect(self.save)

        exportBtn = QPushButton('Export')
        exportBtn.clicked.connect(self.export)

        self.dataGui = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(self.fileLabel)
        layout.addWidget(loadBtn)
        layout.addWidget(importSprBtn)
        layout.addWidget(saveBtn)
        layout.addWidget(exportBtn)
        self.dataGui.setLayout(layout)

        self.vWindow.addParameterGui(self.dataGui, name=self.DEFAULT['nameGUI'])

    def interconnectGui(self, ptGui, spotViewerGui):
        ''' connect with the other GUIs of the signal analyser - needed for the
        post-load refresh and for Export's graph/viewer access '''
        self.ptGui = ptGui
        self.spotViewerGui = spotViewerGui

    def _updateFileLabel(self):
        ''' update the displayed folder/filename '''
        self.fileLabel.setText(f'{self.folder}\n{self.fileMainName}')

    def _selectFile(self):
        ''' select a saved dataset with a native file dialog
        return (folder, fileMainName) or (None, None) if cancelled '''
        dialog = QFileDialog()
        # start in the folder of the last loaded dataset, if any
        startFolder = self.folder if self.folder is not None else self.viscope.dataFolder
        dialog.setDirectory(str(startFolder))
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilter("Numpy arrays (*.npz)")
        dialog.setViewMode(QFileDialog.ViewMode.List)
        filenames = []
        if dialog.exec():
            filenames = dialog.selectedFiles()

        if filenames:
            p = Path(filenames[0])
            fileMainName = '_'.join(p.stem.split('_')[:-1])
            return str(p.parent), fileMainName
        return None, None

    def selectAndLoad(self):
        ''' prompt for a dataset via the native file dialog and load it if one was
        chosen. return True if a dataset was chosen and loaded, False if the dialog
        was cancelled '''
        folder, fileMainName = self._selectFile()
        if fileMainName is None:
            return False

        self._load(folder, fileMainName)
        return True

    def importSpr(self):
        ''' select an SPR excel file, convert each sheet into a plim dataset (saved
        next to the excel file, see SprFileData) and load one of them.
        return True if a dataset was loaded '''
        startFolder = self.folder if self.folder is not None else self.viscope.dataFolder
        fileName, _ = QFileDialog.getOpenFileName(None, 'Import SPR sensorgrams', str(startFolder),
                                                  'Excel files (*.xlsx *.xls)')
        if not fileName:
            return False

        from plim.algorithm.sprFileData import SprFileData
        try:
            sprData = SprFileData(fileName)
            fileMainNames = sprData.save()
        except Exception as e:
            logger.error(f'SPR import of {fileName} failed: {e}')
            return False
        if not fileMainNames:
            logger.warning(f'{fileName}: no sheet with (time, signal) columns')
            return False

        # more sheets: let the user choose which one to display
        fileMainName = fileMainNames[0]
        if len(fileMainNames) > 1:
            fileMainName, ok = QInputDialog.getItem(None, 'Import SPR',
                                                    f'{len(fileMainNames)} sheets converted - display:',
                                                    fileMainNames, 0, False)
            if not ok:
                return False

        self._load(str(Path(fileName).parent), fileMainName)
        return True

    def _load(self, folder, fileMainName):
        ''' load the dataset and refresh the GUIs '''
        self.folder = folder
        self.fileMainName = fileMainName
        self.device.loadFile(folder, fileMainName)
        self._updateFileLabel()

        # no live device tick to rely on - refresh everything explicitly.
        # spotViewerGui must go first: it populates pointLayer.data to match
        # the newly loaded spot count, which the sigUpdateData emit below
        # relies on - it triggers PositionTrackGUI.updatePlasmonViewer()
        # pushing the (new) table length into pointLayer.features, and that
        # raises if pointLayer.data hasn't been resized to match yet
        if self.spotViewerGui is not None:
            self.spotViewerGui.updateGui()
        if self.ptGui is not None:
            self.ptGui.updateGui()
            # updateGui() only redraws the graph - resync SignalWidget's own
            # displayed magicgui fields too, and notify other GUIs (e.g. the
            # plasmon viewer) that the underlying data changed
            self.ptGui.positionTrack.redrawWidget()
            self.ptGui.positionTrack.sigUpdateData.emit()

    def save(self):
        ''' write back to the currently loaded folder/fileMainName, no dialog '''
        if self.fileMainName is None:
            logger.warning('no dataset loaded yet - nothing to save')
            return
        self.device.fileData.saveAllFile(self.folder, self.fileMainName)
        logger.info('saving data')

    def export(self):
        ''' export a viewer screenshot, the signal/flow graphs and the info table '''
        dialog = QFileDialog()
        dialog.setDirectory(str(self.viscope.dataFolder))
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        folder = None
        if dialog.exec():
            folder = dialog.selectedFiles()

        if not folder:
            return
        folder = folder[0]

        viewer = self.spotViewerGui.viewer
        viewer.theme = 'light'
        viewer.screenshot(path=folder + '/image.png')
        viewer.theme = 'dark'
        logger.info('viewer image exported')

        exporter = pyqtgraph.exporters.ImageExporter(self.ptGui.positionTrack.graph.plotItem)
        exporter.export(folder + '/signal.png')
        logger.info('signal graph exported')

        exporter = pyqtgraph.exporters.ImageExporter(self.ptGui.flowTrack.graph.plotItem)
        exporter.export(folder + '/flow.png')
        logger.info('flow graph exported')

        self.device.spotData.saveInfoFile(folder, 'infoTable.txt')
        logger.info('info data exported')


if __name__ == "__main__":
    pass

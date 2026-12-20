import CellTable from './CellTable.jsx';
import ApiImage from '../documents/ApiImage.jsx';

export default function Evidence({ item, onSource }) {
  return (
    <div className="evidence-item">
      <button className="source" onClick={() => onSource(item)}>
        Page {item.page}{' '}
        <span>
          {item.type}
          {item.reference ? ` · ${item.reference}` : ''}
        </span>
      </button>
      <p className="excerpt">{item.content}</p>
      {item.cells?.length > 0 && <CellTable cells={item.cells} />}
      {['chart', 'diagram', 'image'].includes(item.type) && item.image_url && (
        <button
          className="visual-source"
          onClick={() => onSource(item)}
          aria-label={`View ${item.type} evidence on page ${item.page}`}
        >
          <ApiImage
            loading="lazy"
            path={item.image_url}
            alt={`${item.type} source on page ${item.page}`}
          />
        </button>
      )}
    </div>
  );
}
